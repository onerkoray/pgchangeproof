//! Ed25519 digital signing and strict RFC 8032 verification for PgChangeProof evidence and artifacts.
//! Uses canonical domain-separated messages so signatures cannot be replayed across subjects.
use anyhow::{Context, Result, ensure};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::OpenOptions,
    io::{Read, Write},
    path::Path,
};
use zeroize::Zeroizing;

pub const SECRET_KEY_SCHEMA: &str = "pgchangeproof.secret-key/1";
pub const PUBLIC_KEY_SCHEMA: &str = "pgchangeproof.public-key/1";
pub const KEYRING_SCHEMA: &str = "pgchangeproof.keyring/1";
pub const SIGNATURE_SCHEMA: &str = "pgchangeproof.signature/1";
pub const ALGORITHM: &str = "ed25519";
pub const SUBJECT_EVIDENCE: &str = "evidence";
pub const SUBJECT_ARTIFACT: &str = "artifact";

const KEY_FILE_LIMIT: usize = 4096;
const KEYRING_FILE_LIMIT: usize = 32768;
const SIG_FILE_LIMIT: usize = 8192;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SecretKeyFile {
    pub schema: String,
    pub algorithm: String,
    pub key_id: String,
    pub label: String,
    pub seed_b64: String,
    pub public_b64: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct PublicKeyFile {
    pub schema: String,
    pub algorithm: String,
    pub key_id: String,
    pub label: String,
    pub public_b64: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct KeyringEntry {
    pub key_id: String,
    pub label: String,
    pub public_b64: String,
    pub active: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct KeyringFile {
    pub schema: String,
    pub algorithm: String,
    pub keys: Vec<KeyringEntry>,
}

/// Verified trust store backed by either a single public key or a multi-key rotation keyring.
pub struct TrustStore {
    active: Vec<(VerifyingKey, PublicKeyFile)>,
}

impl TrustStore {
    fn find_active(&self, key_id: &str) -> Result<&(VerifyingKey, PublicKeyFile)> {
        self.active
            .iter()
            .find(|(_, meta)| meta.key_id == key_id)
            .context("untrusted or revoked signer key")
    }

    pub fn verify_evidence(
        &self,
        env: &SignatureEnvelope,
        manifest_sha256: &str,
        archive_sha256: &str,
    ) -> Result<&PublicKeyFile> {
        let (vk, meta) = self.find_active(&env.key_id)?;
        verify_evidence(vk, meta, env, manifest_sha256, archive_sha256)?;
        Ok(meta)
    }

    pub fn verify_artifact(
        &self,
        env: &SignatureEnvelope,
        file_name: &str,
        file_sha256: &str,
    ) -> Result<&PublicKeyFile> {
        let (vk, meta) = self.find_active(&env.key_id)?;
        verify_artifact(vk, meta, env, file_name, file_sha256)?;
        Ok(meta)
    }

    pub fn active_key_ids(&self) -> Vec<String> {
        self.active.iter().map(|(_, m)| m.key_id.clone()).collect()
    }
}

pub fn build_keyring(entries: Vec<(PublicKeyFile, bool)>) -> Result<KeyringFile> {
    ensure!((1..=32).contains(&entries.len()), "invalid keyring size");
    let mut seen = std::collections::BTreeSet::new();
    let mut out = Vec::with_capacity(entries.len());
    let mut any_active = false;
    for (meta, active) in entries {
        ensure!(
            meta.schema == PUBLIC_KEY_SCHEMA
                && meta.algorithm == ALGORITHM
                && valid_label(&meta.label)
                && is_lower_hex(&meta.key_id, 16),
            "invalid public key metadata"
        );
        let pub_bytes = decode_fixed::<32>(&meta.public_b64)?;
        ensure!(key_id(&pub_bytes) == meta.key_id, "public key id mismatch");
        let _ = VerifyingKey::from_bytes(&pub_bytes).context("invalid ed25519 public key")?;
        ensure!(seen.insert(meta.key_id.clone()), "duplicate key id");
        if active {
            any_active = true;
        }
        out.push(KeyringEntry {
            key_id: meta.key_id,
            label: meta.label,
            public_b64: meta.public_b64,
            active,
        });
    }
    ensure!(any_active, "keyring requires at least one active key");
    out.sort_by(|a, b| a.key_id.cmp(&b.key_id));
    Ok(KeyringFile {
        schema: KEYRING_SCHEMA.into(),
        algorithm: ALGORITHM.into(),
        keys: out,
    })
}

pub fn load_trust_store(path: &Path) -> Result<TrustStore> {
    let raw = read_bounded(path, KEYRING_FILE_LIMIT)?;
    let probe: serde_json::Value = serde_json::from_slice(&raw)?;
    match probe.get("schema").and_then(|v| v.as_str()) {
        Some(PUBLIC_KEY_SCHEMA) => {
            let (vk, meta) = load_public_key(path)?;
            Ok(TrustStore {
                active: vec![(vk, meta)],
            })
        }
        Some(KEYRING_SCHEMA) => {
            let kr: KeyringFile = serde_json::from_slice(&raw)?;
            ensure!(
                kr.schema == KEYRING_SCHEMA
                    && kr.algorithm == ALGORITHM
                    && (1..=32).contains(&kr.keys.len()),
                "invalid keyring metadata"
            );
            ensure!(raw == to_canonical_json(&kr)?, "non-canonical keyring");
            let mut seen = std::collections::BTreeSet::new();
            let mut active = Vec::new();
            for entry in kr.keys {
                ensure!(
                    valid_label(&entry.label) && is_lower_hex(&entry.key_id, 16),
                    "invalid keyring entry"
                );
                let pub_bytes = decode_fixed::<32>(&entry.public_b64)?;
                ensure!(key_id(&pub_bytes) == entry.key_id, "keyring id mismatch");
                let vk =
                    VerifyingKey::from_bytes(&pub_bytes).context("invalid ed25519 public key")?;
                ensure!(seen.insert(entry.key_id.clone()), "duplicate key id");
                if entry.active {
                    active.push((
                        vk,
                        PublicKeyFile {
                            schema: PUBLIC_KEY_SCHEMA.into(),
                            algorithm: ALGORITHM.into(),
                            key_id: entry.key_id,
                            label: entry.label,
                            public_b64: entry.public_b64,
                        },
                    ));
                }
            }
            ensure!(!active.is_empty(), "keyring has no active keys");
            Ok(TrustStore { active })
        }
        _ => anyhow::bail!("unsupported trust store schema"),
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SignatureEnvelope {
    pub schema: String,
    pub algorithm: String,
    pub subject: String,
    pub key_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub manifest_sha256: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub archive_sha256: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub file_name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub file_sha256: Option<String>,
    pub signature_b64: String,
}

fn sha256_hex(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn is_lower_hex(s: &str, len: usize) -> bool {
    s.len() == len
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

pub fn valid_label(label: &str) -> bool {
    !label.is_empty()
        && label.len() <= 64
        && label
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
}

pub fn valid_file_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 128
        && name != "."
        && name != ".."
        && !name.contains('/')
        && !name.contains('\\')
        && !name.contains('\n')
        && !name.contains('\r')
        && !name.contains('\0')
        && name.bytes().all(|b| b.is_ascii_graphic() || b == b' ')
}

pub fn key_id(public_bytes: &[u8; 32]) -> String {
    sha256_hex(public_bytes)[..16].to_owned()
}

fn decode_fixed<const N: usize>(b64: &str) -> Result<[u8; N]> {
    let raw = STANDARD.decode(b64).context("invalid base64")?;
    ensure!(raw.len() == N, "invalid decoded length");
    raw.try_into()
        .map_err(|_| anyhow::anyhow!("invalid decoded length"))
}

fn evidence_message(manifest_sha256: &str, archive_sha256: &str, key_id: &str) -> Result<Vec<u8>> {
    ensure!(is_lower_hex(manifest_sha256, 64), "invalid manifest digest");
    ensure!(is_lower_hex(archive_sha256, 64), "invalid archive digest");
    ensure!(is_lower_hex(key_id, 16), "invalid key id");
    Ok(
        format!("pgchangeproof.sig.v1\nevidence\n{manifest_sha256}\n{archive_sha256}\n{key_id}\n")
            .into_bytes(),
    )
}

fn artifact_message(file_name: &str, file_sha256: &str, key_id: &str) -> Result<Vec<u8>> {
    ensure!(valid_file_name(file_name), "invalid artifact file name");
    ensure!(is_lower_hex(file_sha256, 64), "invalid artifact digest");
    ensure!(is_lower_hex(key_id, 16), "invalid key id");
    Ok(
        format!("pgchangeproof.sig.v1\nartifact\n{file_name}\n{file_sha256}\n{key_id}\n")
            .into_bytes(),
    )
}

fn read_bounded(path: &Path, limit: usize) -> Result<Vec<u8>> {
    let sm = path.symlink_metadata()?;
    ensure!(
        sm.is_file() && sm.len() > 0 && sm.len() <= limit as u64,
        "invalid file"
    );
    let f = OpenOptions::new().read(true).open(path)?;
    let m = f.metadata()?;
    ensure!(m.is_file() && m.len() == sm.len(), "invalid file");
    let mut buf = Vec::with_capacity(m.len() as usize);
    f.take(limit as u64 + 1).read_to_end(&mut buf)?;
    ensure!(buf.len() == m.len() as usize, "truncated read");
    Ok(buf)
}

pub fn write_new_file(path: &Path, bytes: &[u8], secret: bool) -> Result<()> {
    if let Some(parent) = path.parent()
        && !parent.as_os_str().is_empty()
    {
        std::fs::create_dir_all(parent)?;
    }
    let mut opts = OpenOptions::new();
    opts.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(if secret { 0o600 } else { 0o644 });
    }
    #[cfg(not(unix))]
    let _ = secret;
    let mut file = opts.open(path)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    Ok(())
}

pub fn to_canonical_json<T: Serialize>(value: &T) -> Result<Vec<u8>> {
    let mut out = serde_json::to_vec_pretty(value)?;
    out.push(b'\n');
    Ok(out)
}

pub fn generate_keypair(label: &str) -> Result<(SecretKeyFile, PublicKeyFile)> {
    ensure!(valid_label(label), "invalid key label");
    let mut seed = Zeroizing::new([0u8; 32]);
    getrandom::fill(seed.as_mut()).map_err(|_| anyhow::anyhow!("entropy unavailable"))?;
    let signing = SigningKey::from_bytes(&seed);
    let verifying = signing.verifying_key();
    let pub_bytes = verifying.to_bytes();
    let kid = key_id(&pub_bytes);
    let pub_b64 = STANDARD.encode(pub_bytes);
    let seed_b64 = Zeroizing::new(STANDARD.encode(seed.as_ref()));
    Ok((
        SecretKeyFile {
            schema: SECRET_KEY_SCHEMA.into(),
            algorithm: ALGORITHM.into(),
            key_id: kid.clone(),
            label: label.into(),
            seed_b64: seed_b64.to_string(),
            public_b64: pub_b64.clone(),
        },
        PublicKeyFile {
            schema: PUBLIC_KEY_SCHEMA.into(),
            algorithm: ALGORITHM.into(),
            key_id: kid,
            label: label.into(),
            public_b64: pub_b64,
        },
    ))
}

pub fn load_secret_key(path: &Path) -> Result<(SigningKey, SecretKeyFile)> {
    let raw = read_bounded(path, KEY_FILE_LIMIT)?;
    let meta: SecretKeyFile = serde_json::from_slice(&raw)?;
    ensure!(
        meta.schema == SECRET_KEY_SCHEMA
            && meta.algorithm == ALGORITHM
            && valid_label(&meta.label)
            && is_lower_hex(&meta.key_id, 16),
        "invalid secret key metadata"
    );
    let seed = Zeroizing::new(decode_fixed::<32>(&meta.seed_b64)?);
    let pub_bytes = decode_fixed::<32>(&meta.public_b64)?;
    let signing = SigningKey::from_bytes(&seed);
    let derived = signing.verifying_key().to_bytes();
    ensure!(derived == pub_bytes, "secret key public mismatch");
    ensure!(key_id(&derived) == meta.key_id, "secret key id mismatch");
    Ok((signing, meta))
}

pub fn load_public_key(path: &Path) -> Result<(VerifyingKey, PublicKeyFile)> {
    let raw = read_bounded(path, KEY_FILE_LIMIT)?;
    let meta: PublicKeyFile = serde_json::from_slice(&raw)?;
    ensure!(
        meta.schema == PUBLIC_KEY_SCHEMA
            && meta.algorithm == ALGORITHM
            && valid_label(&meta.label)
            && is_lower_hex(&meta.key_id, 16),
        "invalid public key metadata"
    );
    let pub_bytes = decode_fixed::<32>(&meta.public_b64)?;
    ensure!(key_id(&pub_bytes) == meta.key_id, "public key id mismatch");
    let verifying = VerifyingKey::from_bytes(&pub_bytes).context("invalid ed25519 public key")?;
    Ok((verifying, meta))
}

pub fn load_signature(path: &Path) -> Result<SignatureEnvelope> {
    let raw = read_bounded(path, SIG_FILE_LIMIT)?;
    let env: SignatureEnvelope = serde_json::from_slice(&raw)?;
    ensure!(
        env.schema == SIGNATURE_SCHEMA
            && env.algorithm == ALGORITHM
            && is_lower_hex(&env.key_id, 16),
        "invalid signature envelope"
    );
    let canonical = to_canonical_json(&env)?;
    ensure!(raw == canonical, "non-canonical signature envelope");
    Ok(env)
}

pub fn sign_evidence(
    signing_key: &SigningKey,
    meta: &SecretKeyFile,
    manifest_sha256: &str,
    archive_sha256: &str,
) -> Result<SignatureEnvelope> {
    let msg = evidence_message(manifest_sha256, archive_sha256, &meta.key_id)?;
    let sig = signing_key.sign(&msg);
    Ok(SignatureEnvelope {
        schema: SIGNATURE_SCHEMA.into(),
        algorithm: ALGORITHM.into(),
        subject: SUBJECT_EVIDENCE.into(),
        key_id: meta.key_id.clone(),
        manifest_sha256: Some(manifest_sha256.into()),
        archive_sha256: Some(archive_sha256.into()),
        file_name: None,
        file_sha256: None,
        signature_b64: STANDARD.encode(sig.to_bytes()),
    })
}

pub fn verify_evidence(
    verifying_key: &VerifyingKey,
    meta: &PublicKeyFile,
    env: &SignatureEnvelope,
    manifest_sha256: &str,
    archive_sha256: &str,
) -> Result<()> {
    ensure!(
        env.schema == SIGNATURE_SCHEMA
            && env.algorithm == ALGORITHM
            && env.subject == SUBJECT_EVIDENCE
            && env.key_id == meta.key_id
            && env.file_name.is_none()
            && env.file_sha256.is_none()
            && env.manifest_sha256.as_deref() == Some(manifest_sha256)
            && env.archive_sha256.as_deref() == Some(archive_sha256),
        "evidence signature mismatch"
    );
    let sig_bytes = decode_fixed::<64>(&env.signature_b64)?;
    let signature = Signature::from_bytes(&sig_bytes);
    let msg = evidence_message(manifest_sha256, archive_sha256, &meta.key_id)?;
    verifying_key
        .verify_strict(&msg, &signature)
        .context("invalid signature")
}

pub fn sign_artifact(
    signing_key: &SigningKey,
    meta: &SecretKeyFile,
    file_name: &str,
    file_sha256: &str,
) -> Result<SignatureEnvelope> {
    let msg = artifact_message(file_name, file_sha256, &meta.key_id)?;
    let sig = signing_key.sign(&msg);
    Ok(SignatureEnvelope {
        schema: SIGNATURE_SCHEMA.into(),
        algorithm: ALGORITHM.into(),
        subject: SUBJECT_ARTIFACT.into(),
        key_id: meta.key_id.clone(),
        manifest_sha256: None,
        archive_sha256: None,
        file_name: Some(file_name.into()),
        file_sha256: Some(file_sha256.into()),
        signature_b64: STANDARD.encode(sig.to_bytes()),
    })
}

pub fn verify_artifact(
    verifying_key: &VerifyingKey,
    meta: &PublicKeyFile,
    env: &SignatureEnvelope,
    file_name: &str,
    file_sha256: &str,
) -> Result<()> {
    ensure!(
        env.schema == SIGNATURE_SCHEMA
            && env.algorithm == ALGORITHM
            && env.subject == SUBJECT_ARTIFACT
            && env.key_id == meta.key_id
            && env.manifest_sha256.is_none()
            && env.archive_sha256.is_none()
            && env.file_name.as_deref() == Some(file_name)
            && env.file_sha256.as_deref() == Some(file_sha256),
        "artifact signature mismatch"
    );
    let sig_bytes = decode_fixed::<64>(&env.signature_b64)?;
    let signature = Signature::from_bytes(&sig_bytes);
    let msg = artifact_message(file_name, file_sha256, &meta.key_id)?;
    verifying_key
        .verify_strict(&msg, &signature)
        .context("invalid signature")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn pair(label: &str) -> (SigningKey, SecretKeyFile, VerifyingKey, PublicKeyFile) {
        let (sec, pubf) = generate_keypair(label).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let sp = dir.path().join("k.key");
        let pp = dir.path().join("k.pub");
        write_new_file(&sp, &to_canonical_json(&sec).unwrap(), true).unwrap();
        write_new_file(&pp, &to_canonical_json(&pubf).unwrap(), false).unwrap();
        let (sk, sm) = load_secret_key(&sp).unwrap();
        let (vk, pm) = load_public_key(&pp).unwrap();
        (sk, sm, vk, pm)
    }

    #[test]
    fn evidence_sign_and_strict_verify() {
        let (sk, sm, vk, pm) = pair("ci-primary");
        let m = "a".repeat(64);
        let a = "b".repeat(64);
        let env = sign_evidence(&sk, &sm, &m, &a).unwrap();
        assert!(verify_evidence(&vk, &pm, &env, &m, &a).is_ok());

        // Tampered manifest or archive digest must fail.
        assert!(verify_evidence(&vk, &pm, &env, &"c".repeat(64), &a).is_err());
        assert!(verify_evidence(&vk, &pm, &env, &m, &"d".repeat(64)).is_err());

        // Tampered signature byte must fail.
        let mut sig_bytes = decode_fixed::<64>(&env.signature_b64).unwrap();
        sig_bytes[0] ^= 0x01;
        let mut bad_sig = env.clone();
        bad_sig.signature_b64 = STANDARD.encode(sig_bytes);
        assert!(verify_evidence(&vk, &pm, &bad_sig, &m, &a).is_err());

        // Wrong signer key must fail.
        let (_, _, other_vk, other_pm) = pair("ci-other");
        assert!(verify_evidence(&other_vk, &other_pm, &env, &m, &a).is_err());
    }

    #[test]
    fn artifact_sign_and_cross_domain_rejection() {
        let (sk, sm, vk, pm) = pair("release-signer");
        let d = "e".repeat(64);
        let env = sign_artifact(&sk, &sm, "SHA256SUMS", &d).unwrap();
        assert!(verify_artifact(&vk, &pm, &env, "SHA256SUMS", &d).is_ok());
        assert!(verify_artifact(&vk, &pm, &env, "OTHER", &d).is_err());
        assert!(verify_artifact(&vk, &pm, &env, "SHA256SUMS", &"f".repeat(64)).is_err());

        // Cross-domain replay: artifact signature cannot verify as evidence.
        assert!(verify_evidence(&vk, &pm, &env, &d, &d).is_err());
    }

    #[test]
    fn rejects_noncanonical_and_overwrite() {
        let (sk, sm, _, _) = pair("canon-test");
        let env = sign_artifact(&sk, &sm, "SHA256SUMS", &"1".repeat(64)).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("sig.json");
        let canonical = to_canonical_json(&env).unwrap();
        write_new_file(&p, &canonical, false).unwrap();
        assert!(write_new_file(&p, &canonical, false).is_err());
        assert!(load_signature(&p).is_ok());

        let compact = serde_json::to_vec(&env).unwrap();
        let p2 = dir.path().join("compact.json");
        fs::write(&p2, compact).unwrap();
        assert!(load_signature(&p2).is_err());
    }

    #[test]
    fn rejects_invalid_labels_and_names() {
        assert!(generate_keypair("").is_err());
        assert!(generate_keypair("../bad").is_err());
        assert!(!valid_file_name("../escape"));
        assert!(!valid_file_name("a/b"));
        assert!(!valid_file_name("a\\b"));
        assert!(valid_file_name("SHA256SUMS"));
        assert!(valid_file_name("pgchangeproof-0.5.0-m5.zip"));
    }

    #[test]
    fn rejects_secret_key_public_mismatch() {
        let (mut sec, _) = generate_keypair("mismatch").unwrap();
        let (_, other_pub) = generate_keypair("other").unwrap();
        sec.public_b64 = other_pub.public_b64;
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("bad.key");
        fs::write(&p, to_canonical_json(&sec).unwrap()).unwrap();
        assert!(load_secret_key(&p).is_err());
    }

    #[test]
    fn keyring_rotation_revocation_and_canonical_checks() {
        let (sk1, sm1, _, pm1) = pair("ci-old");
        let (sk2, sm2, _, pm2) = pair("ci-new");
        let m = "a".repeat(64);
        let a = "b".repeat(64);
        let sig1 = sign_evidence(&sk1, &sm1, &m, &a).unwrap();
        let sig2 = sign_evidence(&sk2, &sm2, &m, &a).unwrap();

        let dir = tempfile::tempdir().unwrap();
        let active_kr = build_keyring(vec![(pm1.clone(), true), (pm2.clone(), true)]).unwrap();
        let kp = dir.path().join("active.keyring.json");
        write_new_file(&kp, &to_canonical_json(&active_kr).unwrap(), false).unwrap();
        let store = load_trust_store(&kp).unwrap();
        assert_eq!(store.active_key_ids().len(), 2);
        assert!(store.verify_evidence(&sig1, &m, &a).is_ok());
        assert!(store.verify_evidence(&sig2, &m, &a).is_ok());

        // Duplicate key_id must fail.
        assert!(build_keyring(vec![(pm1.clone(), true), (pm1.clone(), true)]).is_err());
        // No active keys must fail.
        assert!(build_keyring(vec![(pm1.clone(), false)]).is_err());

        // Revoke old key -> sig1 rejected, sig2 accepted.
        let rotated = build_keyring(vec![(pm1, false), (pm2, true)]).unwrap();
        let rp = dir.path().join("rotated.keyring.json");
        write_new_file(&rp, &to_canonical_json(&rotated).unwrap(), false).unwrap();
        let rstore = load_trust_store(&rp).unwrap();
        assert!(rstore.verify_evidence(&sig1, &m, &a).is_err());
        assert!(rstore.verify_evidence(&sig2, &m, &a).is_ok());

        // Non-canonical keyring JSON must fail.
        let cp = dir.path().join("compact.keyring.json");
        fs::write(&cp, serde_json::to_vec(&rotated).unwrap()).unwrap();
        assert!(load_trust_store(&cp).is_err());
    }
}

//! CLI subcommands for Ed25519 key generation, evidence/artifact signing and artifact verification.
use crate::{bundle, hash};
use anyhow::{Context, Result, ensure};
use pcp_sign::{
    build_keyring, generate_keypair, load_public_key, load_secret_key, load_signature,
    load_trust_store, sign_artifact, sign_evidence, to_canonical_json, write_new_file,
};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    fs::OpenOptions,
    io::Read,
    path::{Component, Path, PathBuf},
};

const MAX_ARTIFACT_BYTES: u64 = 256 * 1024 * 1024;
const MAX_SUMS_BYTES: u64 = 4 * 1024 * 1024;

#[derive(clap::Args)]
pub struct KeygenArgs {
    /// New secret key output path (must not exist)
    #[arg(long)]
    secret: PathBuf,
    /// New public key output path (must not exist)
    #[arg(long)]
    public: PathBuf,
    /// Human-readable key label
    #[arg(long, default_value = "pgchangeproof-local")]
    label: String,
}

#[derive(clap::Args)]
pub struct SignArgs {
    /// Ed25519 secret key JSON created by keygen
    #[arg(long)]
    key: PathBuf,
    /// Evidence directory or .pcpe archive to sign
    #[arg(long, conflicts_with = "file", required_unless_present = "file")]
    bundle: Option<PathBuf>,
    /// Required manifest SHA-256 pin when signing --bundle
    #[arg(long, requires = "bundle")]
    sha256: Option<String>,
    /// Regular release artifact file to sign (e.g. SHA256SUMS)
    #[arg(long, conflicts_with = "bundle", required_unless_present = "bundle")]
    file: Option<PathBuf>,
    /// New signature output path (must not exist)
    #[arg(long)]
    out: PathBuf,
}

#[derive(clap::Args)]
pub struct VerifyFileArgs {
    /// Regular file to verify
    #[arg(long)]
    file: PathBuf,
    /// Ed25519 signature envelope JSON
    #[arg(long)]
    sig: PathBuf,
    /// Trusted Ed25519 public key JSON or pgchangeproof.keyring/1 trust store
    #[arg(long)]
    pubkey: PathBuf,
}

#[derive(clap::Args)]
pub struct KeyringArgs {
    /// New canonical keyring JSON output path (must not exist)
    #[arg(long)]
    out: PathBuf,
    /// Public key JSON files to include (1 to 32)
    #[arg(long, required = true)]
    add: Vec<PathBuf>,
    /// Key IDs (16 lowercase hex chars) to mark revoked (active=false)
    #[arg(long)]
    revoke: Vec<String>,
}

#[derive(clap::Args)]
pub struct VerifySumsArgs {
    /// Reject any unlisted file or symlink. The sums file and supplied signature must live at the root.
    #[arg(long)]
    strict: bool,
    /// Path to deterministic LF SHA256SUMS file
    #[arg(long)]
    sums: PathBuf,
    /// Optional base directory for relative paths (defaults to sums parent directory)
    #[arg(long)]
    root: Option<PathBuf>,
    /// Optional Ed25519 signature envelope for SHA256SUMS
    #[arg(long, requires = "pubkey")]
    sig: Option<PathBuf>,
    /// Trusted Ed25519 public key JSON or pgchangeproof.keyring/1 trust store
    #[arg(long, requires = "sig")]
    pubkey: Option<PathBuf>,
}

fn read_regular_file(path: &Path, limit: u64) -> Result<(String, String)> {
    let sm = path.symlink_metadata()?;
    ensure!(sm.is_file() && sm.len() <= limit, "invalid artifact file");
    let file_name = path
        .file_name()
        .and_then(|n| n.to_str())
        .context("invalid file name")?;
    ensure!(
        pcp_sign::valid_file_name(file_name),
        "invalid artifact file name"
    );
    let mut f = OpenOptions::new().read(true).open(path)?;
    let mut buf = Vec::new();
    f.by_ref().take(limit + 1).read_to_end(&mut buf)?;
    ensure!(buf.len() as u64 == sm.len(), "artifact read mismatch");
    Ok((file_name.to_owned(), hash(&buf)))
}

pub fn keygen(args: KeygenArgs, code: &mut u8) -> Result<u8> {
    ensure!(
        pcp_evidence::absent(&args.secret) && pcp_evidence::absent(&args.public),
        "output exists"
    );
    ensure!(args.secret != args.public, "key paths must differ");
    let (sec, pubf) = generate_keypair(&args.label)?;
    let sec_bytes = to_canonical_json(&sec)?;
    let pub_bytes = to_canonical_json(&pubf)?;
    *code = 4;
    write_new_file(&args.secret, &sec_bytes, true)?;
    write_new_file(&args.public, &pub_bytes, false)?;
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.keygen/1",
            "algorithm": pcp_sign::ALGORITHM,
            "key_id": pubf.key_id,
            "label": pubf.label
        })
    );
    Ok(0)
}

pub fn sign(args: SignArgs, code: &mut u8) -> Result<u8> {
    ensure!(pcp_evidence::absent(&args.out), "output exists");
    let (sk, meta) = load_secret_key(&args.key)?;
    let envelope = if let Some(bundle_path) = &args.bundle {
        let pin = args
            .sha256
            .as_deref()
            .context("missing --sha256 for bundle")?;
        *code = 3;
        let (_, manifest_sha256, archive_sha256) =
            bundle::load_with_digests(bundle_path, Some(pin))?;
        sign_evidence(&sk, &meta, &manifest_sha256, &archive_sha256)?
    } else {
        let file_path = args.file.as_deref().context("missing --file")?;
        let (file_name, file_sha256) = read_regular_file(file_path, MAX_ARTIFACT_BYTES)?;
        sign_artifact(&sk, &meta, &file_name, &file_sha256)?
    };
    let bytes = to_canonical_json(&envelope)?;
    let sig_hash = hash(&bytes);
    *code = 4;
    write_new_file(&args.out, &bytes, false)?;
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.sign/1",
            "algorithm": envelope.algorithm,
            "subject": envelope.subject,
            "key_id": envelope.key_id,
            "signature_sha256": sig_hash
        })
    );
    Ok(0)
}

pub fn verify_file(args: VerifyFileArgs, code: &mut u8) -> Result<u8> {
    *code = 3;
    let store = load_trust_store(&args.pubkey)?;
    let env = load_signature(&args.sig)?;
    let (file_name, file_sha256) = read_regular_file(&args.file, MAX_ARTIFACT_BYTES)?;
    let pub_meta = store.verify_artifact(&env, &file_name, &file_sha256)?;
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.verify-file/1",
            "integrity": "valid",
            "file_name": file_name,
            "file_sha256": file_sha256,
            "key_id": pub_meta.key_id,
            "label": pub_meta.label
        })
    );
    Ok(0)
}

pub fn keyring(args: KeyringArgs, code: &mut u8) -> Result<u8> {
    ensure!(pcp_evidence::absent(&args.out), "output exists");
    ensure!((1..=32).contains(&args.add.len()), "invalid keyring size");
    let revoked: BTreeSet<String> = args.revoke.into_iter().collect();
    *code = 3;
    let mut loaded = Vec::with_capacity(args.add.len());
    let mut known_ids = BTreeSet::new();
    for path in &args.add {
        let (_, meta) = load_public_key(path)?;
        known_ids.insert(meta.key_id.clone());
        let active = !revoked.contains(&meta.key_id);
        loaded.push((meta, active));
    }
    *code = 2;
    for r in &revoked {
        ensure!(known_ids.contains(r), "revoked key id not found in keyring");
    }
    let kr = build_keyring(loaded)?;
    let active_key_ids: Vec<String> = kr
        .keys
        .iter()
        .filter(|k| k.active)
        .map(|k| k.key_id.clone())
        .collect();
    let bytes = to_canonical_json(&kr)?;
    *code = 4;
    write_new_file(&args.out, &bytes, false)?;
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.keyring-summary/1",
            "keys_total": kr.keys.len(),
            "keys_active": active_key_ids.len(),
            "active_key_ids": active_key_ids
        })
    );
    Ok(0)
}

fn is_lower_hex_64(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn stream_sha256_regular(root: &Path, rel_posix: &str) -> Result<String> {
    ensure!(
        !rel_posix.is_empty()
            && rel_posix
                .split('/')
                .all(|part| !matches!(part, "" | "." | ".."))
            && !rel_posix.contains(':')
            && !rel_posix.contains('\\')
            && !rel_posix.contains('\0'),
        "invalid relative path"
    );
    let rel_path = Path::new(rel_posix);
    let mut cur = root.to_path_buf();
    let comps: Vec<Component<'_>> = rel_path.components().collect();
    ensure!(!comps.is_empty(), "empty path");
    for (idx, comp) in comps.iter().enumerate() {
        let Component::Normal(seg) = comp else {
            anyhow::bail!("unsafe path component");
        };
        cur.push(seg);
        let sm = cur.symlink_metadata()?;
        ensure!(!sm.file_type().is_symlink(), "symlink rejected");
        if idx + 1 < comps.len() {
            ensure!(sm.is_dir(), "expected directory");
        } else {
            ensure!(sm.is_file(), "expected regular file");
        }
    }
    let expected_len = cur.symlink_metadata()?.len();
    let mut file = OpenOptions::new().read(true).open(&cur)?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    let mut total = 0u64;
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        total += n as u64;
        ensure!(total <= expected_len, "file grew during read");
    }
    ensure!(total == expected_len, "truncated read");
    Ok(format!("{:x}", hasher.finalize()))
}

pub fn verify_sums(args: VerifySumsArgs, code: &mut u8) -> Result<u8> {
    *code = 3;
    let sums_sm = args.sums.symlink_metadata()?;
    ensure!(
        sums_sm.is_file() && sums_sm.len() > 0 && sums_sm.len() <= MAX_SUMS_BYTES,
        "invalid sums file"
    );
    let sums_name = args
        .sums
        .file_name()
        .and_then(|n| n.to_str())
        .context("invalid sums file name")?;
    ensure!(
        pcp_sign::valid_file_name(sums_name),
        "invalid sums file name"
    );
    let mut sums_bytes = Vec::with_capacity(sums_sm.len() as usize);
    OpenOptions::new()
        .read(true)
        .open(&args.sums)?
        .take(MAX_SUMS_BYTES + 1)
        .read_to_end(&mut sums_bytes)?;
    ensure!(
        sums_bytes.len() as u64 == sums_sm.len(),
        "sums read mismatch"
    );
    let sums_sha256 = hash(&sums_bytes);

    let mut signer_key_id: Option<String> = None;
    if let (Some(sig_path), Some(pub_path)) = (&args.sig, &args.pubkey) {
        let store = load_trust_store(pub_path)?;
        let env = load_signature(sig_path)?;
        let pub_meta = store.verify_artifact(&env, sums_name, &sums_sha256)?;
        signer_key_id = Some(pub_meta.key_id.clone());
    }

    let text = std::str::from_utf8(&sums_bytes)?;
    ensure!(
        text.ends_with('\n') && !text.contains('\r') && !text.contains('\0'),
        "sums must use LF endings"
    );
    let root_dir = match args.root {
        Some(p) => p,
        None => args
            .sums
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."))
            .to_path_buf(),
    };
    let root_sm = root_dir.symlink_metadata()?;
    ensure!(
        !root_sm.file_type().is_symlink() && root_sm.is_dir(),
        "invalid root directory"
    );

    let mut expected = std::collections::BTreeSet::<std::path::PathBuf>::new();
    if args.strict {
        let root = root_dir.canonicalize()?;
        for path in std::iter::once(&args.sums).chain(args.sig.iter()) {
            ensure!(
                path.symlink_metadata()?.is_file()
                    && path.canonicalize()?.parent() == Some(root.as_path())
            );
            ensure!(expected.insert(path.file_name().context("missing name")?.into()));
        }
    }
    let mut prev: Option<&str> = None;
    let mut count = 0usize;
    for line in text.lines() {
        let (expected_hex, rel) = line.split_once("  ").context("malformed sums line")?;
        ensure!(is_lower_hex_64(expected_hex), "invalid sha256 hex");
        if let Some(p) = prev {
            ensure!(p < rel, "sums entries must be strictly sorted and unique");
        }
        prev = Some(rel);
        if args.strict {
            ensure!(expected.insert(rel.into()));
        }
        let actual_hex = stream_sha256_regular(&root_dir, rel)?;
        ensure!(actual_hex == expected_hex, "digest mismatch");
        count += 1;
    }
    ensure!(count >= 1, "empty sums file");
    if args.strict {
        let mut pending = vec![root_dir.clone()];
        while let Some(dir) = pending.pop() {
            for entry in std::fs::read_dir(&dir)? {
                let entry = entry?;
                let kind = entry.file_type()?;
                if kind.is_dir() {
                    pending.push(entry.path());
                } else {
                    ensure!(
                        kind.is_file() && expected.remove(entry.path().strip_prefix(&root_dir)?)
                    );
                }
            }
        }
        ensure!(expected.is_empty());
    }

    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.verify-sums/1",
            "integrity": "valid",
            "files_verified": count,
            "strict": args.strict,
            "sums_sha256": sums_sha256,
            "signature_verified": signer_key_id.is_some(),
            "signer_key_id": signer_key_id
        })
    );
    Ok(0)
}

mod analysis;
mod bundle;
mod calibrate;
mod cluster;
mod contention;
mod contracts;
mod docker;
mod endurance;
mod experiment;
mod gate;
mod ha;
mod inspect;
mod lint;
mod lint_legacy;
mod load;
mod migration;
mod sign;
mod stress;
use anyhow::{Result, ensure};
use clap::{Parser, Subcommand};
use pcp_spec::*;
use sha2::{Digest, Sha256};
use std::{
    path::PathBuf,
    process::ExitCode,
    sync::atomic::{AtomicBool, Ordering},
};
static CANCELED: AtomicBool = AtomicBool::new(false);
fn check_cancel() -> Result<()> {
    ensure!(!CANCELED.load(Ordering::Acquire), "interrupted");
    Ok(())
}
fn hash(b: &[u8]) -> String {
    format!("{:x}", Sha256::digest(b))
}
#[derive(Parser)]
#[command(
    version,
    about = "PostgreSQL migration evidence lab for reviewed synthetic fixtures"
)]
struct Cli {
    #[command(subcommand)]
    command: Action,
}
#[derive(Subcommand)]
enum Action {
    /// Require all submitted PostgreSQL majors to pass their original and independent merge policies.
    Gate(Box<gate::Args>),
    /// Assess a local promotion snapshot without connecting to a server or changing roles.
    HaCheck(ha::Args),
    /// Summarize repeated signed paired workloads. Diagnostic only.
    Calibrate(calibrate::Args),
    /// Exercise a disposable local cluster with a bounded synthetic workload. Diagnostic only.
    Stress(stress::Args),
    /// Run mixed readers, writers, deadlock recovery and long transactions on a disposable cluster.
    Contention(contention::Args),
    /// Exercise durable storage, maintenance and crash recovery on an isolated local server.
    Endurance(endurance::Args),
    /// Run an uninterrupted disk soak with per-minute evidence and two crash checks.
    Soak(endurance::SoakArgs),
    /// Emit a sanitized, structured JSON summary of a verified evidence bundle offline.
    Inspect(inspect::InspectArgs),
    /// Statically lint a migration plan and SQL steps for transaction, lock, and risk findings.
    Lint(lint::LintArgs),
    /// Generate a new Ed25519 keypair for signing evidence and release artifacts.
    Keygen(sign::KeygenArgs),
    /// Build a canonical multi-key Ed25519 trust store (pgchangeproof.keyring/1).
    Keyring(sign::KeyringArgs),
    /// Sign a verified evidence bundle or a release artifact with an Ed25519 secret key.
    Sign(sign::SignArgs),
    /// Verify a regular release artifact file against an Ed25519 signature and public key or keyring.
    VerifyFile(sign::VerifyFileArgs),
    /// Verify every entry in a deterministic SHA256SUMS manifest and optional Ed25519 signature.
    VerifySums(sign::VerifySumsArgs),
    /// Rehearse in a network-isolated, resource-limited Docker container.
    Docker {
        #[arg(long)]
        plan: PathBuf,
        #[arg(long)]
        out: PathBuf,
        #[command(flatten)]
        limits: docker::Limits,
    },
    /// Reclaim non-active resources from the current user's Docker registry.
    Cleanup,
    #[command(hide = true)]
    Worker,
    /// Validate an experiment and its referenced files without opening a database
    Check {
        #[arg(long)]
        plan: PathBuf,
    },
    /// Start a fresh loopback-only PostgreSQL cluster and run a reviewed experiment
    Run {
        #[arg(long)]
        plan: PathBuf,
        #[arg(long)]
        out: PathBuf,
    },
    /// Check installed native PostgreSQL tools, or check the local Docker daemon.
    Doctor {
        #[arg(long, conflicts_with = "docker", required_unless_present = "docker")]
        pg: Option<u16>,
        #[arg(long)]
        docker: bool,
    },
    /// Validate a directory against its manifest pin, then write a single .pcpe archive.
    Pack(Transfer),
    /// Verify a .pcpe archive against its manifest pin and restore a new directory.
    Unpack(Transfer),
    /// Check hashes and regenerate the original decision offline
    Verify {
        #[arg(long)]
        bundle: PathBuf,
        #[arg(long)]
        sha256: Option<String>,
        /// Optional Ed25519 signature envelope to verify producer identity
        #[arg(long, requires = "pubkey")]
        sig: Option<PathBuf>,
        /// Trusted Ed25519 public key JSON
        #[arg(long, requires = "sig")]
        pubkey: Option<PathBuf>,
    },
    /// Bind a verified recording to its exact reviewed plan and SQL. Returns the recorded gate status.
    Audit {
        #[arg(long)]
        plan: PathBuf,
        #[arg(long)]
        bundle: PathBuf,
        #[arg(long)]
        sha256: String,
        #[arg(long)]
        pg: u16,
        /// Require an isolated Docker runtime receipt with confirmed cleanup.
        #[arg(long)]
        require_docker: bool,
        /// Optional Ed25519 signature envelope to verify producer identity
        #[arg(long, requires = "pubkey")]
        sig: Option<PathBuf>,
        /// Trusted Ed25519 public key JSON
        #[arg(long, requires = "sig")]
        pubkey: Option<PathBuf>,
    },
    /// Re-evaluate observed measurements under a different policy, without modifying the original
    Judge {
        #[arg(long)]
        bundle: PathBuf,
        #[arg(long)]
        policy: PathBuf,
        #[arg(long)]
        sha256: Option<String>,
    },
}
#[derive(clap::Args)]
struct Transfer {
    #[arg(long)]
    bundle: PathBuf,
    #[arg(long)]
    out: PathBuf,
    /// Expected SHA-256 of manifest.json, not the .pcpe file
    #[arg(long)]
    sha256: String,
}
fn transfer(args: Transfer, pack: bool, code: &mut u8) -> Result<u8> {
    ensure!(pcp_evidence::absent(&args.out));
    *code = 3;
    let meta = args.bundle.symlink_metadata()?;
    ensure!(if pack { meta.is_dir() } else { meta.is_file() });
    if pack {
        // Creating a file anywhere in the source inventory would invalidate it.
        let source = args.bundle.canonicalize()?;
        *code = 2;
        let absolute = std::env::current_dir()?.join(&args.out);
        for ancestor in absolute.ancestors().skip(1) {
            if ancestor.try_exists()? {
                ensure!(!ancestor.canonicalize()?.starts_with(&source));
                break;
            }
        }
        *code = 3;
    }
    let snapshot = pcp_evidence::Snapshot::open(&args.bundle)?;
    let e = bundle::validate(&snapshot, Some(&args.sha256))?;
    let archive = snapshot.encode()?;
    let digest = hash(&archive);
    *code = 4;
    check_cancel()?;
    if pack {
        snapshot.write_archive(&args.out)?
    } else {
        snapshot.write_directory(&args.out)?
    }
    println!(
        "{}",
        serde_json::json!({"schema":"pgchangeproof.transfer/1","operation":if pack{"pack"}else{"unpack"},"archive_sha256":digest,"bytes":archive.len(),"manifest_sha256":args.sha256,"recorded_verdict":pcp_policy::evaluate(&e,&e.policy).verdict})
    );
    Ok(0)
}
fn doctor(pg: Option<u16>, code: &mut u8) -> Result<u8> {
    if let Some(major) = pg {
        ensure!(matches!(major, 16..=18));
        *code = 4;
        let mut versions = std::collections::BTreeMap::new();
        for name in [
            "postgres",
            "initdb",
            "pg_ctl",
            "pg_dump",
            "pg_restore",
            "trueup",
        ] {
            let value = cluster::capture(cluster::cmd(name).arg("--version"), &[0])?;
            let raw = std::str::from_utf8(&value)?.trim();
            let version = if name == "trueup" {
                ensure!(raw == "trueup 0.8.2");
                "0.8.2"
            } else {
                let v = raw.split_whitespace().nth(2).unwrap_or_default();
                ensure!(
                    v.starts_with(&format!("{major}."))
                        && v.bytes().all(|b| b.is_ascii_digit() || b == b'.')
                );
                v
            };
            versions.insert(name, version.to_owned());
        }
        println!(
            "{}",
            serde_json::json!({"schema":"pgchangeproof.doctor/1","runtime":"native","tools":versions,"ready":true})
        );
    } else {
        *code = 4;
        let version = docker::version()?;
        println!(
            "{}",
            serde_json::json!({"schema":"pgchangeproof.doctor/1","runtime":"docker","server":version,"ready":true})
        );
    }
    Ok(0)
}
fn entry(code: &mut u8) -> Result<u8> {
    let cli = Cli::parse();
    ctrlc::set_handler(|| CANCELED.store(true, Ordering::Release))?;
    match cli.command {
        Action::Gate(args) => gate::run(*args, code),
        Action::HaCheck(args) => ha::run(args, code),
        Action::Stress(args) => stress::run(args, code),
        Action::Contention(args) => contention::run(args, code),
        Action::Endurance(args) => endurance::run(args, code),
        Action::Soak(args) => endurance::soak(args, code),
        Action::Calibrate(args) => calibrate::run(args, code),
        Action::Inspect(args) => inspect::run(args, code),
        Action::Lint(args) => lint::run(args, code),
        Action::Keygen(args) => sign::keygen(args, code),
        Action::Keyring(args) => sign::keyring(args, code),
        Action::Sign(args) => sign::sign(args, code),
        Action::VerifyFile(args) => sign::verify_file(args, code),
        Action::VerifySums(args) => sign::verify_sums(args, code),
        Action::Pack(args) => transfer(args, true, code),
        Action::Unpack(args) => transfer(args, false, code),
        Action::Doctor { pg, .. } => doctor(pg, code),
        Action::Worker => {
            *code = 4;
            docker::worker()?;
            Ok(0)
        }
        Action::Cleanup => {
            *code = 4;
            let n = docker::sweep()?;
            println!(
                "{}",
                serde_json::json!({"schema":"pgchangeproof.cleanup/1","reclaimed":n})
            );
            Ok(0)
        }
        Action::Docker { plan, out, limits } => {
            limits.validate()?;
            ensure!(pcp_evidence::absent(&out));
            let i = experiment::Inputs::load(&plan)?;
            *code = 4;
            let e = docker::execute(&i, &limits)?;
            let r = pcp_policy::evaluate(&e, &e.policy);
            let digest = bundle::save(&out, &e, &r)?;
            println!(
                "{}",
                serde_json::json!({"verdict":r.verdict,"manifest_sha256":digest,"runtime":e.runtime})
            );
            Ok(r.verdict.exit())
        }
        Action::Check { plan } => {
            experiment::Inputs::load(&plan)?;
            println!(
                "{}",
                serde_json::json!({"schema":"pgchangeproof.check/1","valid":true})
            );
            Ok(0)
        }
        Action::Run { plan, out } => {
            ensure!(pcp_evidence::absent(&out), "output exists");
            let i = experiment::Inputs::load(&plan)?;
            *code = 4;
            let e = experiment::run(&i)?;
            let r = pcp_policy::evaluate(&e, &e.policy);
            let digest = bundle::save(&out, &e, &r)?;
            println!(
                "{}",
                serde_json::json!({"verdict":r.verdict,"manifest_sha256":digest})
            );
            Ok(r.verdict.exit())
        }
        Action::Verify {
            bundle,
            sha256,
            sig,
            pubkey,
        } => {
            *code = 3;
            let (e, manifest_sha256, archive_sha256) =
                bundle::load_with_digests(&bundle, sha256.as_deref())?;
            let mut signer_key_id: Option<String> = None;
            if let (Some(sig_path), Some(pub_path)) = (sig, pubkey) {
                let store = pcp_sign::load_trust_store(&pub_path)?;
                let env = pcp_sign::load_signature(&sig_path)?;
                let pub_meta = store.verify_evidence(&env, &manifest_sha256, &archive_sha256)?;
                signer_key_id = Some(pub_meta.key_id.clone());
            }
            println!(
                "{}",
                serde_json::json!({
                    "integrity": "valid",
                    "manifest_pinned": sha256.is_some(),
                    "signature_verified": signer_key_id.is_some(),
                    "signer_key_id": signer_key_id,
                    "recorded_verdict": pcp_policy::evaluate(&e, &e.policy).verdict
                })
            );
            Ok(0)
        }
        Action::Audit {
            plan,
            bundle,
            sha256,
            pg,
            require_docker,
            sig,
            pubkey,
        } => {
            ensure!(matches!(pg, 16..=18));
            let input = experiment::Inputs::load(&plan)?;
            *code = 3;
            let (e, manifest_sha256, archive_sha256) =
                bundle::load_with_digests(&bundle, Some(&sha256))?;
            bundle::bind(&input, &e, pg, require_docker)?;
            let mut signer_key_id: Option<String> = None;
            if let (Some(sig_path), Some(pub_path)) = (sig, pubkey) {
                let store = pcp_sign::load_trust_store(&pub_path)?;
                let env = pcp_sign::load_signature(&sig_path)?;
                let pub_meta = store.verify_evidence(&env, &manifest_sha256, &archive_sha256)?;
                signer_key_id = Some(pub_meta.key_id.clone());
            }
            let verdict = pcp_policy::evaluate(&e, &e.policy).verdict;
            println!(
                "{}",
                serde_json::json!({
                    "schema": "pgchangeproof.audit/1",
                    "integrity": "valid",
                    "input_match": true,
                    "manifest_sha256": sha256,
                    "signature_verified": signer_key_id.is_some(),
                    "signer_key_id": signer_key_id,
                    "recorded_verdict": verdict,
                    "postgres": e.postgres,
                    "docker": e.runtime.is_some()
                })
            );
            Ok(verdict.exit())
        }
        Action::Judge {
            bundle,
            policy,
            sha256,
        } => {
            let p: Policy = serde_json::from_slice(&experiment::read(&policy, 16384)?)?;
            ensure!(p.valid());
            *code = 3;
            let e = bundle::load(&bundle, sha256.as_deref())?;
            let r = pcp_policy::evaluate(&e, &p);
            println!("{}", serde_json::to_string_pretty(&r)?);
            Ok(r.verdict.exit())
        }
    }
}
fn main() -> ExitCode {
    let mut code = 2;
    let result = entry(&mut code);
    if check_cancel().is_err() {
        return ExitCode::from(130);
    }
    match result {
        Ok(v) => ExitCode::from(v),
        Err(e) => {
            // Never print driver or upstream messages (they can contain SQL and values).
            eprintln!(
                "pgchangeproof: {}",
                match code {
                    2 => "invalid inputs or existing destination",
                    3 => "invalid evidence bundle",
                    _ => "experiment or publication failed",
                }
            );
            if code == 4 {
                for cause in e.chain() {
                    let msg = cause.to_string();
                    if [
                        "docker cleanup",
                        "docker worker",
                        "docker create",
                        "docker unavailable",
                        "docker command failed",
                        "docker deadline or cancellation",
                        "docker evidence",
                        "isolation verification",
                        "cgroup mismatch",
                        "mount mismatch",
                        "version mismatch",
                        "receipt mismatch",
                        "database connection",
                        "startup barrier",
                        "baseline contract",
                        "migration session",
                        "lock observer",
                        "experiment",
                        "provision",
                        "initdb",
                        "teardown",
                        "synthetic fixture",
                        "dump",
                        "restore candidate",
                        "initial trueup",
                        "candidate trueup",
                        "fresh restore",
                        "restore trueup",
                        "fixture comparison failed",
                        "trueup missing",
                        "trueup version",
                        "startup failed",
                        "unsupported trueup version",
                        "tool unavailable",
                        "external tool failed",
                        "subprocess limit",
                        "scope mismatch",
                        "startup deadline",
                    ]
                    .contains(&msg.as_str())
                    {
                        eprintln!("stage: {msg}")
                    }
                }
            }
            ExitCode::from(code)
        }
    }
}

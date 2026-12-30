//! One immutable image per run. Only the host controls the local Docker daemon.
use crate::experiment::Inputs;
#[cfg(unix)]
use crate::{check_cancel, experiment, hash};
#[cfg(unix)]
use anyhow::{Context, bail};
use anyhow::{Result, ensure};
use pcp_spec::Evidence;
#[cfg(unix)]
use pcp_spec::Runtime;
use serde::{Deserialize, Serialize};
#[cfg(unix)]
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Seek, Write},
    os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt},
    path::{Path, PathBuf},
    process::Command,
    thread,
    time::{Duration, Instant},
};
#[cfg(unix)]
const MIB: u64 = 1048576;
#[cfg(any(unix, test))]
const LABEL: &str = "org.pgchangeproof.run";
#[derive(clap::Args, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Limits {
    /// Exact local SHA-256 image ID, including sha256 prefix
    #[arg(long)]
    pub image: String,
    #[arg(long)]
    pub pg: u16,
    #[arg(long, default_value_t = 2000)]
    pub cpu_millis: u32,
    #[arg(long, default_value_t = 1024)]
    pub memory_mib: u32,
    #[arg(long, default_value_t = 96)]
    pub pids: u32,
    #[arg(long, default_value_t = 512)]
    pub tmp_mib: u32,
    #[arg(long, default_value_t = 300)]
    pub deadline_s: u32,
}
fn hex(s: &str, n: usize) -> bool {
    s.len() == n
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
impl Limits {
    pub fn validate(&self) -> Result<()> {
        ensure!(
            self.image
                .strip_prefix("sha256:")
                .is_some_and(|s| hex(s, 64))
        );
        ensure!(
            matches!(self.pg, 16..=18)
                && (250..=8000).contains(&self.cpu_millis)
                && (512..=8192).contains(&self.memory_mib)
                && (48..=512).contains(&self.pids)
                && (256..=4096).contains(&self.tmp_mib)
                && self.tmp_mib + 192 <= self.memory_mib
                && (1..=1800).contains(&self.deadline_s)
        );
        Ok(())
    }
    #[cfg(any(unix, test))]
    fn args(&self, id: &str) -> Vec<String> {
        let mut args: Vec<String> = [
            "create",
            "--pull=never",
            "--interactive",
            "--rm",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--user=999:999",
            "--cgroupns=private",
            "--ipc=private",
            "--shm-size=64m",
            "--log-driver=none",
            "--no-healthcheck",
            "--ulimit=nofile=1024:1024",
            "--entrypoint=/bin/pgchangeproof",
        ]
        .into_iter()
        .map(String::from)
        .collect();
        args.extend([
            format!("--name=pcp-{id}"),
            format!("--label={LABEL}={id}"),
            "--cpu-period=100000".to_string(),
            format!("--cpu-quota={}", self.cpu_millis * 100),
            format!("--memory={}m", self.memory_mib),
            format!("--memory-swap={}m", self.memory_mib),
            format!("--pids-limit={}", self.pids),
            format!(
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={}m,mode=1777",
                self.tmp_mib
            ),
            format!(
                "--env=PATH=/bin:/usr/lib/postgresql/{}/bin:/usr/bin",
                self.pg
            ),
            self.image.clone(),
            "worker".into(),
        ]);
        args
    }
}
#[cfg(unix)]
fn docker() -> Command {
    let mut c = crate::cluster::cmd("docker");
    c.args(["--host", "unix:///var/run/docker.sock"])
        .env("HOME", "/")
        .env("DOCKER_CONFIG", "/nonexistent");
    c
}
#[cfg(unix)]
// Anonymous files avoid pipe back-pressure. Never include worker output in diagnostics.
fn invoke(mut c: Command, input: &[u8], deadline: Instant, cancel: bool) -> Result<Vec<u8>> {
    let mut stdin = tempfile::tempfile()?;
    stdin.write_all(input)?;
    stdin.rewind()?;
    let mut log = tempfile::tempfile()?;
    let mut errors = tempfile::tempfile()?;
    let mut child = c
        .stdin(stdin)
        .stdout(log.try_clone()?)
        .stderr(errors.try_clone()?)
        .spawn()
        .context("docker unavailable")?;
    loop {
        if let Some(status) = child.try_wait()? {
            if !status.success() {
                let mut err = String::new();
                let _ = errors.rewind();
                let _ = errors.take(8192).read_to_string(&mut err);
                for l in err.lines() {
                    if l.starts_with("stage: ")
                        && l.len() < 55
                        && l[7..].bytes().all(|b| b.is_ascii_lowercase() || b == b' ')
                    {
                        eprintln!("{l}")
                    }
                }
                bail!("docker command failed")
            }
            break;
        }
        if Instant::now() > deadline
            || (cancel && check_cancel().is_err())
            || log.metadata()?.len() > 4 * MIB
            || errors.metadata()?.len() > MIB
        {
            let _ = child.kill();
            let _ = child.wait();
            bail!("docker deadline or cancellation")
        }
        thread::sleep(Duration::from_millis(40));
    }
    ensure!(log.metadata()?.len() <= 4 * MIB);
    log.rewind()?;
    let mut data = vec![];
    log.read_to_end(&mut data)?;
    Ok(data)
}
#[cfg(unix)]
fn control(args: &[&str]) -> Result<String> {
    let mut cmd = docker();
    cmd.args(args);
    Ok(String::from_utf8(invoke(
        cmd,
        &[],
        Instant::now() + Duration::from_secs(45),
        false,
    )?)?
    .trim()
    .to_owned())
}
#[cfg(unix)]
fn registry() -> Result<PathBuf> {
    let home = PathBuf::from(std::env::var_os("HOME").context("home")?);
    ensure!(home.is_absolute());
    let root = home.join(".pgchangeproof-m1");
    if !root.try_exists()? {
        match fs::DirBuilder::new().mode(0o700).create(&root) {
            Ok(()) => (),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e.into()),
        }
    }
    let meta = root.symlink_metadata()?;
    ensure!(meta.is_dir() && meta.permissions().mode() & 0o077 == 0);
    Ok(root)
}
#[cfg(unix)]
fn owned(id: &str) -> Result<String> {
    ensure!(hex(id, 32));
    let result = control(&[
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        &format!("label={LABEL}={id}"),
        "--filter",
        &format!("name=^/pcp-{id}$"),
    ])?;
    ensure!(result.is_empty() || hex(&result, 64), "ownership mismatch");
    Ok(result)
}
#[cfg(unix)]
fn remove(id: &str, path: &Path) -> Result<()> {
    let expected = fs::read_to_string(path)?;
    let cid = owned(id)?;
    if !cid.is_empty() {
        ensure!(expected.is_empty() || expected == cid, "ownership mismatch");
        let _ = control(&["rm", "-fv", &cid]);
        ensure!(owned(id)?.is_empty(), "teardown");
    }
    fs::remove_file(path)?;
    Ok(())
}
#[cfg(unix)]
pub fn sweep() -> Result<usize> {
    let mut n = 0;
    for ent in fs::read_dir(registry()?)? {
        let ent = ent?;
        let path = ent.path();
        let name = ent.file_name();
        let id = name.to_string_lossy();
        if !hex(&id, 32) || !ent.file_type()?.is_file() {
            continue;
        }
        let f = match File::open(&path) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            Err(e) => return Err(e.into()),
        };
        match f.try_lock() {
            Ok(()) => {}
            Err(std::fs::TryLockError::WouldBlock) => continue,
            Err(e) => return Err(e.into()),
        }
        if !path.exists() {
            continue;
        }
        remove(&id, &path)?;
        n += 1;
    }
    Ok(n)
}
#[cfg(unix)]
pub fn execute(i: &Inputs, limits: &Limits) -> Result<Evidence> {
    limits.validate()?;
    sweep().context("docker cleanup")?;
    let mut token = [0u8; 16];
    getrandom::fill(&mut token).map_err(|_| anyhow::anyhow!("random"))?;
    let id = &hash(&token)[..32];
    let dir = registry()?;
    let path = dir.join(id);
    let mut lease = OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(dir.join(format!(".{id}")))?;
    lease.try_lock()?;
    fs::rename(dir.join(format!(".{id}")), &path)?;
    eprintln!("run {id}");
    let run = (|| -> Result<Evidence> {
        let input = serde_json::to_vec(&(id, limits, i))?;
        ensure!(input.len() <= 8 * MIB as usize);
        let mut create = docker();
        create.args(limits.args(id));
        let raw = invoke(create, &[], Instant::now() + Duration::from_secs(60), false)
            .context("docker create")?;
        let cid = std::str::from_utf8(&raw)?.trim();
        ensure!(hex(cid, 64));
        lease.write_all(cid.as_bytes())?;
        lease.sync_all()?;
        check_cancel()?;
        let mut start = docker();
        start.args(["start", "-ai", cid]);
        let data = invoke(
            start,
            &input,
            Instant::now() + Duration::from_secs(limits.deadline_s.into()),
            true,
        )
        .context("docker worker")?;
        let e: Evidence = serde_json::from_slice(&data).context("docker evidence")?;
        let rt = e.runtime.as_ref().context("runtime receipt")?;
        ensure!(
            rt.run_id == id
                && rt.image_id == limits.image
                && rt.cpu_millis == limits.cpu_millis
                && rt.memory_mib == limits.memory_mib
                && rt.deadline_s == limits.deadline_s
                && rt.pids == limits.pids
                && rt.tmp_mib == limits.tmp_mib
                && !rt.cleanup_confirmed
                && rt.read_only
                && rt.network == "none"
                && rt.cgroup_memory == u64::from(limits.memory_mib) * MIB
                && rt.cgroup_pids == limits.pids
                && rt.cgroup_cpu == format!("{} 100000", limits.cpu_millis * 100)
                && e.engine == env!("CARGO_PKG_VERSION")
                && e.schema
                    == if i.plan.workload.is_some() {
                        pcp_spec::ADVANCED
                    } else {
                        pcp_spec::CURRENT
                    }
                && e.check_workload()
                && match (&e.workload, &i.plan.workload) {
                    (None, None) => true,
                    (Some(v), Some(w)) =>
                        v.clients == w.clients
                            && v.seed == w.seed
                            && v.poll_ms == w.poll_ms
                            && v.cases
                                .iter()
                                .skip(1)
                                .map(|c| &c.id)
                                .eq(w.extra.iter().map(|q| &q.id)),
                    _ => false,
                }
                && e.journal.as_ref().is_some_and(|j| j
                    .valid(e.migration_sqlstate.as_deref(), i.plan.contracts.len())
                    && j.execution
                        == i.plan.execution.clone().unwrap_or_else(
                            || pcp_spec::Execution::atomic(i.plan.migration.len())
                        ))
                && e.input_sha256 == i.digest
                && e.postgres.starts_with(&format!("{}.", limits.pg))
                && e.samples == i.plan.samples
                && serde_json::to_vec(&e.policy)? == serde_json::to_vec(&i.plan.policy)?,
            "receipt mismatch"
        );
        Ok(e)
    })();
    remove(id, &path).context("docker cleanup")?;
    check_cancel()?;
    let mut e = run?;
    e.runtime
        .as_mut()
        .context("runtime receipt")?
        .cleanup_confirmed = true;
    Ok(e)
}
#[cfg(unix)]
fn runtime(id: String, l: &Limits) -> Result<Runtime> {
    let read = |name: &str| -> Result<String> {
        Ok(fs::read_to_string(format!("/sys/fs/cgroup/{name}"))?
            .trim()
            .to_owned())
    };
    let cpu = read("cpu.max")?;
    let mem = read("memory.max")?.parse::<u64>()?;
    let pids = read("pids.max")?.parse::<u32>()?;
    ensure!(
        cpu == format!("{} 100000", l.cpu_millis * 100)
            && mem == u64::from(l.memory_mib) * MIB
            && pids == l.pids,
        "cgroup mismatch"
    );
    let status = fs::read_to_string("/proc/self/status")?;
    ensure!(
        status.contains("Uid:\t999\t999\t999\t999")
            && status.contains("NoNewPrivs:\t1")
            && status.contains("CapEff:\t0000000000000000")
    );
    let mounts = fs::read_to_string("/proc/mounts")?;
    let has = |path: &str, kind: &str, opts: &[&str]| {
        mounts.lines().any(|line| {
            let f: Vec<_> = line.split_whitespace().collect();
            f.len() >= 4
                && f[1] == path
                && (kind.is_empty() || f[2] == kind)
                && opts.iter().all(|o| f[3].split(',').any(|v| v == *o))
        })
    };
    ensure!(
        has("/", "", &["ro"])
            && has(
                "/tmp",
                "tmpfs",
                &[
                    "rw",
                    "noexec",
                    "nodev",
                    "nosuid",
                    &format!("size={}k", l.tmp_mib * 1024)
                ]
            ),
        "mount mismatch"
    );
    ensure!(
        fs::read_dir("/sys/class/net")?.count() == 1
            && Path::new("/sys/class/net/lo").exists()
            && !Path::new("/var/run/docker.sock").exists()
    );
    Ok(Runtime {
        run_id: id,
        image_id: l.image.clone(),
        cpu_millis: l.cpu_millis,
        memory_mib: l.memory_mib,
        pids: l.pids,
        tmp_mib: l.tmp_mib,
        deadline_s: l.deadline_s,
        cgroup_cpu: cpu,
        cgroup_memory: mem,
        cgroup_pids: pids,
        network: "none".into(),
        read_only: true,
        cleanup_confirmed: false,
    })
}
#[cfg(unix)]
pub fn worker() -> Result<()> {
    let mut bytes = vec![];
    std::io::stdin().take(8 * MIB + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= 8 * MIB as usize);
    let (id, l, i): (String, Limits, Inputs) = serde_json::from_slice(&bytes)?;
    l.validate()?;
    ensure!(hex(&id, 32));
    let limit = l.deadline_s;
    thread::spawn(move || {
        thread::sleep(Duration::from_secs(limit.into()));
        std::process::exit(124)
    });
    let rt = runtime(id, &l).context("isolation verification")?;
    let pg = crate::cluster::capture(crate::cluster::cmd("postgres").arg("--version"), &[0])?;
    ensure!(
        std::str::from_utf8(&pg)?.starts_with(&format!("postgres (PostgreSQL) {}.", l.pg)),
        "version mismatch"
    );
    let mut e = experiment::run(&i)?;
    e.runtime = Some(rt);
    serde_json::to_writer(std::io::stdout(), &e)?;
    Ok(())
}

#[cfg(unix)]
pub fn version() -> Result<String> {
    let value = control(&["version", "--format", "{{.Server.Version}}"])?;
    ensure!(
        !value.is_empty()
            && value.len() <= 80
            && value
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".+-_".contains(&b))
    );
    Ok(value)
}

#[cfg(not(unix))]
pub fn sweep() -> Result<usize> {
    anyhow::bail!("docker unavailable")
}

#[cfg(not(unix))]
pub fn execute(_i: &Inputs, limits: &Limits) -> Result<Evidence> {
    limits.validate()?;
    anyhow::bail!("docker unavailable")
}

#[cfg(not(unix))]
pub fn worker() -> Result<()> {
    anyhow::bail!("docker unavailable")
}

#[cfg(not(unix))]
pub fn version() -> Result<String> {
    anyhow::bail!("docker unavailable")
}

#[cfg(test)]
mod tests {
    use super::*;
    fn limits() -> Limits {
        Limits {
            image: format!("sha256:{}", "a".repeat(64)),
            pg: 17,
            cpu_millis: 2000,
            memory_mib: 1024,
            pids: 96,
            tmp_mib: 512,
            deadline_s: 300,
        }
    }
    #[test]
    fn reject_unpinned_or_malformed_images() {
        for image in [
            "postgres:17",
            "sha256:abc",
            "--privileged",
            "postgres@sha256:abcd",
        ] {
            let mut l = limits();
            l.image = image.to_owned();
            assert!(l.validate().is_err())
        }
    }
    #[test]
    fn resource_budget() {
        let mut l = limits();
        assert!(l.validate().is_ok());
        l.cpu_millis = 0;
        assert!(l.validate().is_err());
        l.cpu_millis = 1000;
        l.tmp_mib = 900;
        assert!(l.validate().is_err());
        l.tmp_mib = 256;
        l.deadline_s = 0;
        assert!(l.validate().is_err());
        l.deadline_s = 10;
        l.pids = 0;
        assert!(l.validate().is_err());
        l.pids = 128;
        l.pg = 18;
        assert!(l.validate().is_ok());
        l.pg = 19;
        assert!(l.validate().is_err());
    }
    #[test]
    fn immutable_launch() {
        let l = limits();
        let args = l.args(&"a".repeat(32));
        for required in [
            "--read-only",
            "--pull=never",
            "--rm",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--user=999:999",
            "--cpu-quota=200000",
            "--memory=1024m",
            "--pids-limit=96",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=512m,mode=1777",
        ] {
            assert!(args.iter().any(|s| s == required), "{required}");
        }
        assert!(!args.iter().any(|s| s.contains("docker.sock")
            || s.starts_with("--mount")
            || s.starts_with("--volume")
            || s.starts_with("--publish")
            || s.starts_with("--privileged")));
    }
    #[test]
    fn strict_ids() {
        assert!(!hex("../pcp", 32));
        assert!(!hex(&"A".repeat(64), 64));
        assert!(!hex(&"a".repeat(12), 64));
        assert!(hex(&"b".repeat(64), 64));
    }
}

//! Ephemeral local PostgreSQL for reviewed synthetic inputs only.
use crate::{check_cancel, hash};
use anyhow::{Context, Result, bail, ensure};
use postgres::{Client, NoTls};
use std::{
    fs,
    net::TcpListener,
    path::PathBuf,
    process::{Child, Command, Stdio},
    thread,
    time::{Duration, Instant},
};
use tempfile::TempDir;
pub fn cmd(name: &str) -> Command {
    let mut c = Command::new(name);
    c.env_clear()
        .env("PATH", std::env::var_os("PATH").unwrap_or_default())
        .env("LC_ALL", "C")
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    c
}
pub fn capture(c: &mut Command, allowed: &[i32]) -> Result<Vec<u8>> {
    let file = tempfile::tempfile()?;
    let mut p = c
        .stdout(file.try_clone()?)
        .spawn()
        .context("tool unavailable")?;
    let start = Instant::now();
    loop {
        if let Some(s) = p.try_wait()? {
            ensure!(
                s.code().is_some_and(|v| allowed.contains(&v)),
                "external tool failed"
            );
            break;
        }
        if start.elapsed() > Duration::from_secs(70)
            || check_cancel().is_err()
            || file.metadata()?.len() > 4_194_304
        {
            let _ = p.kill();
            let _ = p.wait();
            bail!("subprocess limit")
        }
        thread::sleep(Duration::from_millis(10));
    }
    use std::io::{Read, Seek};
    let mut f = file;
    ensure!(f.metadata()?.len() <= 4_194_304);
    f.rewind()?;
    let mut out = vec![];
    f.read_to_end(&mut out)?;
    Ok(out)
}
pub struct Cluster {
    dir: TempDir,
    port: u16,
    pw: String,
    builder_pw: String,
    probe_pw: String,
    child: Option<Child>,
}
fn password() -> Result<String> {
    let mut random = [0u8; 32];
    getrandom::fill(&mut random).map_err(|_| anyhow::anyhow!("random source unavailable"))?;
    Ok(hash(&random))
}
impl Cluster {
    pub fn start(databases: &[&str]) -> Result<Self> {
        Self::provision(databases, false)
    }
    pub fn stress_lab() -> Result<Self> {
        Self::provision(&["work"], true)
    }
    fn provision(databases: &[&str], stress: bool) -> Result<Self> {
        let dir = tempfile::tempdir()?;
        let root = dir.path();
        let pw = password()?;
        let key = root.join("pw");
        fs::write(&key, &pw)?;
        let db = root.join("data");
        capture(
            cmd("initdb")
                .args([
                    "--no-locale",
                    "-E",
                    "UTF8",
                    "-U",
                    "bootstrap",
                    "--auth=scram-sha-256",
                    "--pwfile",
                ])
                .arg(&key)
                .arg("-D")
                .arg(&db),
            &[0],
        )
        .context("initdb")?;
        fs::remove_file(key)?;
        let port = TcpListener::bind(("127.0.0.1", 0))?.local_addr()?.port();
        let server = cmd("postgres")
            .arg("-D")
            .arg(&db)
            .args([
                "-h",
                "127.0.0.1",
                "-k",
                "",
                "-p",
                &port.to_string(),
                "-c",
                "jit=off",
                "-c",
                if stress {
                    "max_connections=76"
                } else {
                    "max_connections=20"
                },
                "-c",
                if stress {
                    "shared_buffers=128MB"
                } else {
                    "shared_buffers=16MB"
                },
                "-c",
                "log_statement=none",
                "-c",
                "log_min_error_statement=panic",
            ])
            .stdout(Stdio::null())
            .spawn()?;
        let mut s = Self {
            dir,
            port,
            pw,
            builder_pw: password()?,
            probe_pw: password()?,
            child: Some(server),
        };
        let ready = Instant::now();
        let mut admin = loop {
            check_cancel()?;
            ensure!(
                s.child.as_mut().context("server")?.try_wait()?.is_none(),
                "startup failed"
            );
            if let Ok(a) = s.connect("postgres", "bootstrap") {
                break a;
            }
            ensure!(
                ready.elapsed() < Duration::from_secs(40),
                "startup deadline"
            );
            thread::sleep(Duration::from_millis(40));
        };
        let actual: String = admin.query_one("SHOW data_directory", &[])?.get(0);
        ensure!(
            fs::canonicalize(actual)? == fs::canonicalize(db)?,
            "identity mismatch"
        );
        let v = s.version(&mut admin)?;
        ensure!(
            v.starts_with("18.") || v.starts_with("17.") || v.starts_with("16."),
            "requires PostgreSQL 16/17/18"
        );
        admin.batch_execute(&format!("CREATE ROLE builder LOGIN PASSWORD '{}';CREATE ROLE probe LOGIN PASSWORD '{}';ALTER ROLE probe SET default_transaction_read_only=on; ALTER ROLE probe SET statement_timeout='4s';ALTER ROLE builder SET statement_timeout='8s';ALTER ROLE builder SET lock_timeout='3s';",s.builder_pw,s.probe_pw))?;
        for name in databases {
            admin.batch_execute(&format!("CREATE DATABASE {name} OWNER builder"))?;
        }
        Ok(s)
    }
    pub fn version(&self, c: &mut Client) -> Result<String> {
        let v: String = c.query_one("SHOW server_version", &[])?.get(0);
        Ok(v.split_whitespace().next().context("version")?.into())
    }
    pub fn connect(&self, db: &str, role: &str) -> Result<Client> {
        postgres::Config::new()
            .host("127.0.0.1")
            .port(self.port)
            .dbname(db)
            .user(role)
            .password(match role {
                "builder" => &self.builder_pw,
                "probe" => &self.probe_pw,
                _ => &self.pw,
            })
            .connect_timeout(Duration::from_secs(2))
            .connect(NoTls)
            .context("database connection")
    }
    pub fn grant(&self, db: &str) -> Result<()> {
        self.connect(db,"builder")?.batch_execute("GRANT USAGE ON SCHEMA public TO probe; GRANT SELECT ON ALL TABLES IN SCHEMA public TO probe")?;
        Ok(())
    }
    fn tool(&self, name: &str, db: &str) -> Command {
        let mut c = cmd(name);
        c.env("PGHOST", "127.0.0.1")
            .env("PGPORT", self.port.to_string())
            .env("PGPASSWORD", &self.builder_pw)
            .env("PGUSER", "builder")
            .env("PGSSLMODE", "disable")
            .args(["--no-password", "--dbname", db]);
        c
    }
    fn dump_path(&self) -> PathBuf {
        self.dir.path().join("fixture.dump")
    }
    pub fn dump(&self) -> Result<String> {
        capture(
            self.tool("pg_dump", "base")
                .args(["-Fc", "--no-owner", "--no-acl", "-f"])
                .arg(self.dump_path()),
            &[0],
        )?;
        ensure!(self.dump_path().metadata()?.len() < 64 * 1024 * 1024);
        Ok(hash(&fs::read(self.dump_path())?))
    }
    pub fn restore(&self, source: &Self, db: &str) -> Result<()> {
        capture(
            self.tool("pg_restore", db)
                .args([
                    "--single-transaction",
                    "--no-owner",
                    "--no-privileges",
                    "--no-subscriptions",
                ])
                .arg(source.dump_path()),
            &[0],
        )?;
        self.grant(db)
    }
    pub fn diff(
        &self,
        source: &Self,
        db: &str,
        table: &str,
        columns: &[String],
    ) -> Result<pcp_spec::Diff> {
        let url = |cluster: &Self, name: &str| {
            format!(
                "postgres://probe:{}@127.0.0.1:{}/{name}?sslmode=disable",
                cluster.probe_pw, cluster.port
            )
        };
        let b = capture(
            cmd("trueup")
                .env("TRUEUP_SOURCE", url(source, "base"))
                .env("TRUEUP_TARGET", url(self, db))
                .args([
                    "diff",
                    "--table",
                    table,
                    "--sample",
                    "0",
                    "--no-attribution",
                    "--strategy",
                    "stream",
                    "--jobs",
                    "1",
                    "--format",
                    "json",
                ]),
            &[0, 1],
        )?;
        parse_diff(&b, table, columns)
    }
    pub fn stop(&mut self) -> Result<()> {
        if let Some(mut child) = self.child.take() {
            if child.try_wait()?.is_some() {
                bail!("unexpected server exit")
            }
            let result = cmd("pg_ctl")
                .arg("-D")
                .arg(self.dir.path().join("data"))
                .args(["-m", "fast", "-t", "8", "-w", "stop"])
                .stdout(Stdio::null())
                .status();
            if !result.is_ok_and(|s| s.success()) {
                let _ = child.kill();
                let _ = child.wait();
                bail!("cleanup failed")
            }
            ensure!(child.wait()?.success(), "server exit failed");
        }
        Ok(())
    }
    pub fn finish(mut self) -> Result<()> {
        self.stop()?;
        let temp = std::mem::replace(&mut self.dir, tempfile::tempdir()?);
        temp.close()?;
        Ok(())
    }
}
impl Drop for Cluster {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}
fn parse_diff(bytes: &[u8], table: &str, cols: &[String]) -> Result<pcp_spec::Diff> {
    use serde_json::{Value, json};
    let r: Value = serde_json::from_slice(bytes)?;
    ensure!(
        r["format"] == "trueup.report/1" && r["generator"] == "trueup 0.8.2",
        "unsupported trueup version"
    );
    let tables = r["tables"].as_array().context("tables")?;
    ensure!(
        tables.len() == 1 && tables[0]["table"] == table,
        "scope mismatch"
    );
    let t = &tables[0];
    if t["status"]["kind"] != "compared"
        || t["coercion_failures"] != json!([])
        || r["totals"]["tables_skipped"] != 0
    {
        return Ok(Default::default());
    }
    let num = |k: &str| t[k].as_u64().context("missing counter");
    let d = pcp_spec::Diff {
        compared: true,
        same_columns: t["compared_columns"] == json!(cols)
            && t["source_only_columns"] == json!([])
            && t["target_only_columns"] == json!([]),
        changed: num("changed")?,
        missing: num("only_in_source")?,
        added: num("only_in_target")?,
        source_rows: num("source_rows")?,
        target_rows: num("target_rows")?,
    };
    let common = num("equal")?
        .checked_add(d.changed)
        .context("count overflow")?;
    ensure!(
        common.checked_add(d.missing) == Some(d.source_rows)
            && common.checked_add(d.added) == Some(d.target_rows),
        "inconsistent counters"
    );
    Ok(d)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wrong_version_rejected() {
        assert!(parse_diff(br#"{"format":"trueup.report/2"}"#, "public.a", &[]).is_err())
    }
    #[test]
    fn skipped_not_pass() {
        let b=br#"{"format":"trueup.report/1","generator":"trueup 0.8.2","tables":[{"table":"public.a","status":{"kind":"skipped"}}]}"#;
        assert!(!parse_diff(b, "public.a", &[]).unwrap().compared);
    }
}

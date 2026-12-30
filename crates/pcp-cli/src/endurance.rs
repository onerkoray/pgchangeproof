//! Linux-only disposable storage lab. No facility to target an external database.
use crate::{
    check_cancel,
    cluster::{capture, cmd},
    hash,
};
use anyhow::{Context, Result, ensure};
use postgres::{Client, NoTls};
use serde_json::{Value, json};
use std::{
    fs::{self, File},
    io::Write,
    net::TcpListener,
    path::{Path, PathBuf},
    process::{Child, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

#[derive(clap::Args)]
pub struct Args {
    #[arg(long,value_parser=clap::value_parser!(u16).range(16..=18))]
    pg: u16,
    /// Existing private parent directory on a local disk. A new child is always created.
    #[arg(long)]
    scratch: PathBuf,
    #[arg(long,default_value_t=1800,value_parser=clap::value_parser!(u64).range(30..=7200))]
    seconds: u64,
}
#[derive(clap::Args)]
pub struct SoakArgs {
    #[arg(long,value_parser=clap::value_parser!(u16).range(16..=18))]
    pg: u16,
    /// Private disk-backed scratch parent.
    #[arg(long)]
    scratch: PathBuf,
    /// Short profiles are diagnostic and never qualify for the daily run.
    #[arg(long,default_value_t=1440,value_parser=clap::value_parser!(u64).range(1..=1440))]
    minutes: u64,
}

fn resident_kib(pid: u32) -> Result<u64> {
    let status = fs::read_to_string(format!("/proc/{pid}/status"))?;
    Ok(status
        .lines()
        .find_map(|l| l.strip_prefix("VmRSS:"))
        .and_then(|v| v.split_whitespace().next())
        .context("resident memory")?
        .parse()?)
}

/// Largest tolerated change between the wall clock and the monotonic clock during a soak.
const MAX_CLOCK_STEP: Duration = Duration::from_secs(5);

/// A suspended host freezes the monotonic clock. Reject the run instead of hiding the pause.
/// Clock slewing moves both clocks. Only a step or a suspension separates them.
fn continuous(wall: Duration, monotonic: Duration) -> bool {
    wall.abs_diff(monotonic) <= MAX_CLOCK_STEP
}

const CLIENTS: usize = 4;
const ROWS: i32 = 100_000;
fn us(t: Instant) -> u64 {
    (t.elapsed().as_micros() as u64).max(1)
}
fn summary(mut values: Vec<u64>) -> Result<Value> {
    ensure!(!values.is_empty());
    values.sort_unstable();
    let n = values.len();
    let rank = |p: usize| values[(p * n).div_ceil(100) - 1];
    Ok(json!({"count":n,"p50_us":rank(50),"p95_us":rank(95),"p99_us":rank(99),"max_us":rank(100)}))
}

fn disk(root: &Path) -> Result<Value> {
    let file = root.join("probe");
    let mut data = vec![0u8; 16 * 1024 * 1024];
    getrandom::fill(&mut data).map_err(|_| anyhow::anyhow!("random"))?;
    let mut f = File::create_new(&file)?;
    let t = Instant::now();
    f.write_all(&data)?;
    f.sync_all()?;
    let write = us(t);
    drop(f);
    let t = Instant::now();
    let read = cmd("dd")
        .args(["bs=1M", "iflag=direct", "status=none"])
        .stdin(File::open(&file)?)
        .output()?;
    let elapsed = us(t);
    ensure!(read.status.success() && read.stdout == data, "direct read");
    fs::remove_file(file)?;
    let mut f = File::create_new(root.join("sync"))?;
    let mut times = vec![];
    for block in data.chunks_exact(8192).take(128) {
        let t = Instant::now();
        f.write_all(block)?;
        f.sync_data()?;
        times.push(us(t));
    }
    Ok(
        json!({"bytes":data.len(),"write_sync_us":write,"direct_read_us":elapsed,"readback":true,"sync_us":times}),
    )
}
struct Server<'a> {
    root: &'a Path,
    password: String,
    port: u16,
    child: Option<Child>,
}
impl<'a> Server<'a> {
    fn init(root: &'a Path) -> Result<Self> {
        let mut seed = [0; 32];
        getrandom::fill(&mut seed).map_err(|_| anyhow::anyhow!("random"))?;
        let password = hash(&seed);
        let key = root.join("pw");
        fs::write(&key, &password)?;
        capture(
            cmd("initdb")
                .args([
                    "--no-locale",
                    "-E",
                    "UTF8",
                    "-U",
                    "lab",
                    "--auth=scram-sha-256",
                    "--data-checksums",
                    "--pwfile",
                ])
                .arg(&key)
                .arg("-D")
                .arg(root.join("data")),
            &[0],
        )?;
        fs::remove_file(key)?;
        let port = TcpListener::bind(("127.0.0.1", 0))?.local_addr()?.port();
        Ok(Self {
            root,
            password,
            port,
            child: None,
        })
    }
    fn connect(&self) -> Result<Client> {
        Ok(postgres::Config::new()
            .host("127.0.0.1")
            .port(self.port)
            .dbname("postgres")
            .user("lab")
            .password(&self.password)
            .connect_timeout(Duration::from_secs(3))
            .connect(NoTls)?)
    }
    fn start(&mut self) -> Result<Client> {
        ensure!(self.child.is_none());
        let dir = self.root.join("data");
        let mut command = cmd("postgres");
        command.arg("-D").arg(&dir).args([
            "-h",
            "127.0.0.1",
            "-p",
            &self.port.to_string(),
            "-k",
            "",
        ]);
        for setting in [
            "fsync=on",
            "synchronous_commit=on",
            "full_page_writes=on",
            "autovacuum=on",
            "autovacuum_naptime=2s",
            "checkpoint_timeout=60s",
            "checkpoint_completion_target=0.5",
            "min_wal_size=32MB",
            "max_wal_size=96MB",
            "shared_buffers=16MB",
            "max_connections=16",
            "jit=off",
            "track_io_timing=on",
            "track_wal_io_timing=on",
            "log_statement=none",
            "statement_timeout=60s",
            "log_min_error_statement=panic",
        ] {
            command.args(["-c", setting]);
        }
        self.child = Some(
            command
                .stdout(Stdio::null())
                .stderr(File::create(self.root.join("events"))?)
                .spawn()?,
        );
        let t = Instant::now();
        loop {
            check_cancel()?;
            ensure!(
                t.elapsed().as_secs() < 60
                    && self.child.as_mut().context("child")?.try_wait()?.is_none()
            );
            if let Ok(mut c) = self.connect() {
                let path: String = c.query_one("show data_directory", &[])?.get(0);
                ensure!(fs::canonicalize(path)? == fs::canonicalize(dir)?);
                let enabled:bool=c.query_one("SELECT current_setting('fsync')='on' AND current_setting('synchronous_commit')='on' AND current_setting('full_page_writes')='on' AND current_setting('data_checksums')='on' AND current_setting('autovacuum')='on' AND NOT pg_is_in_recovery()",&[])?.get(0);
                ensure!(enabled);
                return Ok(c);
            }
            thread::sleep(Duration::from_millis(20));
        }
    }
    fn stop(&mut self, immediate: bool) -> Result<()> {
        let child = self.child.as_mut().context("no server")?;
        ensure!(child.try_wait()?.is_none());
        let pid = fs::read_to_string(self.root.join("data/postmaster.pid"))?;
        ensure!(pid.lines().next().context("pid")?.parse::<u32>()? == child.id());
        // Signal only the postmaster spawned for this run. Reap it ourselves.
        let status = cmd("pg_ctl")
            .args(["-D"])
            .arg(self.root.join("data"))
            .args([
                "-m",
                if immediate { "immediate" } else { "fast" },
                "-W",
                "stop",
            ])
            .stdout(Stdio::null())
            .status()?;
        ensure!(status.success());
        let t = Instant::now();
        loop {
            if let Some(exit) = child.try_wait()? {
                ensure!(if immediate {
                    exit.success() || exit.code() == Some(2)
                } else {
                    exit.success()
                });
                self.child = None;
                return Ok(());
            }
            ensure!(t.elapsed().as_secs() < 40);
            thread::sleep(Duration::from_millis(10));
        }
    }
}
impl Drop for Server<'_> {
    fn drop(&mut self) {
        if self.child.is_some()
            && self.stop(false).is_err()
            && let Some(mut c) = self.child.take()
        {
            let _ = c.kill();
            let _ = c.wait();
        }
    }
}

fn stats(db: &mut Client, pg: u16) -> Result<Value> {
    let checkpoint = match pg {
        16 => {
            "SELECT checkpoints_timed,checkpoints_req,buffers_checkpoint,checkpoint_write_time,checkpoint_sync_time FROM pg_stat_bgwriter"
        }
        _ => {
            "SELECT num_timed,num_requested,buffers_written,write_time,sync_time FROM pg_stat_checkpointer"
        }
    };
    let done = if pg == 18 {
        "(SELECT num_done FROM pg_stat_checkpointer)"
    } else {
        "c.timed+c.req"
    };
    let sync = if pg == 18 {
        "SELECT coalesce(sum(fsyncs),0)::bigint,coalesce(sum(fsync_time),0)::float8 FROM pg_stat_io WHERE object='wal'"
    } else {
        "SELECT wal_sync,wal_sync_time FROM pg_stat_wal"
    };
    let sql=format!("SELECT json_build_object('wal_bytes',wal_bytes::bigint,'wal_records',wal_records,'wal_fpi',wal_fpi,
       'wal_syncs',s.n,'wal_sync_us',round(s.t*1000)::bigint,'timed',c.timed,'requested',c.req,
       'completed',{done},'checkpoint_buffers',c.bufs,'checkpoint_write_us',round(c.w*1000)::bigint,'checkpoint_sync_us',round(c.s*1000)::bigint,
       'autovacuum',t.autovacuum_count,'dead_estimate',t.n_dead_tup,'block_reads',d.blks_read,'block_hits',d.blks_hit,
       'block_read_us',round(d.blk_read_time*1000)::bigint,'relation_bytes',pg_total_relation_size('ledger'))::text
       FROM pg_stat_wal CROSS JOIN ({checkpoint}) c(timed,req,bufs,w,s) CROSS JOIN ({sync}) s(n,t)
       CROSS JOIN pg_stat_user_tables t CROSS JOIN pg_stat_database d WHERE t.relname='ledger' AND d.datname=current_database()");
    let msg: String = db.query_one(&sql, &[])?.get(0);
    Ok(serde_json::from_str(&msg)?)
}

fn target(worker: usize, n: usize) -> i32 {
    1 + worker as i32 + CLIENTS as i32 * (((n % 25000) * 7919) % 25000) as i32
}
fn load(
    s: &Server,
    db: &mut Client,
    args: &Args,
    soak: bool,
) -> Result<(Vec<Value>, Vec<usize>, u64)> {
    let mut pool = (0..CLIENTS)
        .map(|_| s.connect())
        .collect::<Result<Vec<_>>>()?;
    let mut frames = vec![];
    let fail = Arc::new(AtomicBool::new(false));
    let (tx, rx) = std::sync::mpsc::channel();
    thread::scope(|scope| -> Result<_> {
        let mut handles = vec![];
        let window = if soak { 60 } else { 30 };
        let pause = if soak { 100 } else { 25 };
        let start = Instant::now();
        let wall = std::time::SystemTime::now();
        let end = start + Duration::from_secs(args.seconds);
        for (id, mut c) in pool.drain(..).enumerate() {
            let abort = fail.clone();
            let metrics = tx.clone();
            handles.push(thread::Builder::new().spawn_scoped(
                scope,
                move || -> Result<usize> {
                    let update = c.prepare("UPDATE ledger SET n=n+1 WHERE id=$1 RETURNING n")?;
                    let mut n = 0;
                    while Instant::now() < end && !abort.load(Ordering::Relaxed) {
                        check_cancel()?;
                        let key = target(id, n);
                        let t = Instant::now();
                        let v: i32 = c.query_one(&update, &[&key])?.try_get(0)?;
                        ensure!(v == 1 + (n / 25000) as i32);
                        metrics.send((id, us(t)))?;
                        n += 1;
                        thread::sleep(Duration::from_millis(pause));
                    }
                    c.batch_execute("SELECT pg_stat_force_next_flush()")?;
                    Ok(n)
                },
            )?);
        }
        drop(tx);
        let monitor = (|| -> Result<()> {
            let mut next = start;
            while next < end {
                next = (next + Duration::from_secs(window)).min(end);
                while Instant::now() < next {
                    check_cancel()?;
                    ensure!(!handles.iter().any(|h| h.is_finished()) || Instant::now() >= end);
                    thread::sleep(
                        next.saturating_duration_since(Instant::now())
                            .min(Duration::from_millis(200)),
                    );
                }
                if next == end {
                    while !handles.iter().all(|h| h.is_finished()) {
                        check_cancel()?;
                        thread::sleep(Duration::from_millis(5));
                    }
                }
                let mut times = vec![];
                let mut counts = [0; CLIENTS];
                for (worker, latency) in rx.try_iter() {
                    times.push(latency);
                    counts[worker] += 1;
                }
                ensure!(counts.iter().all(|n| *n > 0));
                let elapsed = us(start);
                if soak {
                    let civil = wall.elapsed().context("clock moved backwards")?;
                    ensure!(continuous(civil, start.elapsed()), "clock discontinuity");
                }
                let snap = stats(db, args.pg)?;
                if soak {
                    let self_kib = resident_kib(std::process::id())?;
                    let server_kib = resident_kib(s.child.as_ref().context("server")?.id())?;
                    let latency = summary(times)?;
                    let frame = json!({"elapsed_us":elapsed,"counts":counts,"latency":latency,
                        "stats":snap,"runner_kib":self_kib,"postmaster_kib":server_kib});
                    eprintln!("{}", json!({"minute":frames.len()+1,"sample":frame}));
                    frames.push(frame);
                } else {
                    frames.push(json!({"elapsed_us":elapsed,"counts":counts,"latency":summary(times.clone())?,"us":times,"stats":snap}));
                    eprintln!("Completed sample {}", frames.len());
                }
            }
            Ok(())
        })();
        fail.store(true, Ordering::Relaxed);
        let totals = handles
            .into_iter()
            .map(|h| h.join().map_err(|_| anyhow::anyhow!("worker"))?)
            .collect::<Result<Vec<_>>>()?;
        monitor?;
        Ok((frames, totals, us(start)))
    })
}
fn verify(db: &mut Client, counts: &[usize]) -> Result<()> {
    let mut expected = vec![0_i32; ROWS as usize];
    for (id, &count) in counts.iter().enumerate() {
        for i in 0..count {
            expected[target(id, i) as usize - 1] += 1;
        }
    }
    let data = db.query("SELECT n,id FROM ledger ORDER BY id", &[])?;
    ensure!(data.len() == expected.len());
    for (index, (r, n)) in data.into_iter().zip(expected).enumerate() {
        ensure!(r.get::<_, i32>(1) == index as i32 + 1);
        ensure!(r.get::<_, i32>(0) == n);
    }
    Ok(())
}

fn crash(s: &mut Server, mut db: Client, counts: &[usize], round: i32) -> Result<(Client, Value)> {
    db.batch_execute("CHECKPOINT")?;
    db.execute("INSERT INTO marker VALUES ($1)", &[&round])?;
    let mut open = s.connect()?;
    open.batch_execute(
        "BEGIN; INSERT INTO marker VALUES (-1); UPDATE ledger SET n=n+100 WHERE id<=1000",
    )?;
    db.batch_execute("SELECT pg_switch_wal()")?;
    let t = Instant::now();
    s.stop(true)?;
    let shutdown = us(t);
    let stop_log = fs::read_to_string(s.root.join("events"))?;
    ensure!(stop_log.contains("received immediate shutdown request"));
    drop(open);
    drop(db);
    let t = Instant::now();
    let mut recovered = s.start()?;
    let ready = us(t);
    let events = fs::read_to_string(s.root.join("events"))?;
    ensure!(events.contains("redo starts at") && events.contains("redo done at"));
    let ids: Vec<i32> = recovered
        .query("SELECT id FROM marker ORDER BY id", &[])?
        .iter()
        .map(|r| r.get(0))
        .collect();
    ensure!(ids == (1..=round).collect::<Vec<_>>());
    verify(&mut recovered, counts)?;
    Ok((
        recovered,
        json!({"cycle":round,"stop_us":shutdown,"ready_us":ready,"redo":true,"markers":ids,"uncommitted_visible":false,"matched_rows":ROWS}),
    ))
}
pub fn soak(args: SoakArgs, code: &mut u8) -> Result<u8> {
    exercise(
        Args {
            pg: args.pg,
            scratch: args.scratch,
            seconds: args.minutes * 60,
        },
        code,
        true,
    )
}
pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    exercise(args, code, false)
}
fn exercise(args: Args, code: &mut u8, soak: bool) -> Result<u8> {
    ensure!(
        args.seconds.is_multiple_of(30),
        "use complete sampling intervals"
    );
    *code = 4;
    ensure!(cfg!(target_os = "linux") && args.scratch.is_dir());
    #[cfg(unix)]
    if soak {
        use std::os::unix::fs::PermissionsExt;
        let m = fs::symlink_metadata(&args.scratch)?;
        ensure!(
            m.is_dir() && m.permissions().mode() & 0o077 == 0,
            "private scratch"
        );
    }
    let dir = tempfile::tempdir_in(&args.scratch)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(dir.path(), fs::Permissions::from_mode(0o700))?;
    }
    let root = dir.path();
    let fsinfo = cmd("stat").args(["-f", "-c", "%T"]).arg(root).output()?;
    let kind = std::str::from_utf8(&fsinfo.stdout)?.trim();
    ensure!(fsinfo.status.success() && matches!(kind, "ext2/ext3" | "xfs" | "btrfs" | "zfs"));
    let io = disk(root)?;
    let mut s = Server::init(root)?;
    let mut db = s.start()?;
    let version: String = db.query_one("show server_version", &[])?.get(0);
    let version = version.split_whitespace().next().context("version")?;
    ensure!(
        version.starts_with(&format!("{}.", args.pg)),
        "version mismatch"
    );
    db.batch_execute("CREATE TABLE ledger(id int primary key,n int not null,pad text not null) WITH(fillfactor=75,autovacuum_vacuum_scale_factor=0.01,autovacuum_vacuum_threshold=50);
      INSERT INTO ledger SELECT i,0,repeat('x',180) FROM generate_series(1,100000) i;
      CREATE TABLE marker(id int primary key); ANALYZE ledger; CHECKPOINT;SELECT pg_stat_force_next_flush()")?;
    thread::sleep(Duration::from_millis(1200));
    let baseline = stats(&mut db, args.pg)?;
    let (frames, counts, elapsed) = load(&s, &mut db, &args, soak)?;
    ensure!(elapsed >= args.seconds * 1_000_000);
    verify(&mut db, &counts)?;
    let t = Instant::now();
    db.batch_execute("CHECKPOINT")?;
    let force = us(t);
    thread::sleep(Duration::from_millis(1500));
    let final_stats = stats(&mut db, args.pg)?;
    let mut cycles = vec![];
    for round in 1..=2 {
        let (next, receipt) = crash(&mut s, db, &counts, round)?;
        db = next;
        cycles.push(receipt);
    }
    drop(db);
    s.stop(false)?;
    drop(s);
    dir.close()?;
    let schema = if soak {
        "pgchangeproof.soak/1"
    } else {
        "pgchangeproof.endurance/1"
    };
    println!(
        "{}",
        json!({"schema":schema,"engine":env!("CARGO_PKG_VERSION"),"runtime":"native-lab",
      "postgres":version,"seconds":args.seconds,"rows":ROWS,"clients":CLIENTS,"elapsed_us":elapsed,"counts":counts,
      "disk":io,"baseline":baseline,"samples":frames,"final":final_stats,"forced_checkpoint_us":force,
      "recovery":cycles,"durable_settings":true,"cleanup":true})
    );
    Ok(0)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn partitioned_keys_cover_full_table() {
        let mut keys = std::collections::BTreeSet::new();
        for id in 0..CLIENTS {
            for n in 0..25000 {
                assert!(keys.insert(target(id, n)));
            }
            assert_eq!(target(id, 0), target(id, 25000));
        }
        assert_eq!(keys.len(), ROWS as usize);
    }
    #[test]
    fn suspended_time_is_rejected() {
        let day = Duration::from_secs(86_400);
        assert!(continuous(day, day));
        assert!(continuous(day + MAX_CLOCK_STEP, day) && continuous(day, day + MAX_CLOCK_STEP));
        assert!(!continuous(day + Duration::from_secs(6), day));
        assert!(!continuous(day, day + Duration::from_secs(6)));
    }
    #[test]
    fn rank_rounds_up() {
        assert_eq!(summary((1..=101).collect()).unwrap()["p95_us"], 96);
        assert!(summary(vec![]).is_err());
    }
}

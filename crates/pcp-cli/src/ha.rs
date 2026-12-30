//! Evaluate a single fencing and replay observation. This never promotes a database.
use anyhow::{Result, ensure};
use serde::Deserialize;
use std::io::Read;

#[derive(clap::Args)]
pub struct Args {
    /// Read one JSON observation on stdin (maximum 4096 bytes).
    #[arg(long, required = true)]
    stdin: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    schema: String,
    source_system_id: u64,
    candidate_system_id: u64,
    source_timeline: u32,
    replay_timeline: u32,
    required_lsn: String,
    replay_lsn: String,
    source_fenced: bool,
    in_recovery: bool,
    replay_active: bool,
}
fn lsn(s: &str) -> Result<u64> {
    let (h, l) = s
        .split_once('/')
        .ok_or_else(|| anyhow::anyhow!("invalid position"))?;
    for part in [h, l] {
        ensure!((1..=8).contains(&part.len()) && part.bytes().all(|c| c.is_ascii_hexdigit()));
    }
    let n = u64::from_str_radix(h, 16)? << 32 | u64::from_str_radix(l, 16)?;
    ensure!(n != 0);
    Ok(n)
}
fn evaluate(s: &Snapshot) -> Result<(Vec<&'static str>, u64)> {
    ensure!(s.schema == "pgchangeproof.ha-snapshot/1");
    ensure!(
        s.source_system_id > 0
            && s.candidate_system_id > 0
            && s.source_timeline > 0
            && s.replay_timeline > 0
    );
    let gap = lsn(&s.required_lsn)?.saturating_sub(lsn(&s.replay_lsn)?);
    let mut reasons = Vec::new();
    for (ok, reason) in [
        (s.source_fenced, "source_not_fenced"),
        (
            s.source_system_id == s.candidate_system_id,
            "different_cluster",
        ),
        (s.source_timeline == s.replay_timeline, "different_timeline"),
        (s.in_recovery, "not_standby"),
        (s.replay_active, "replay_paused"),
        (gap == 0, "behind_fence"),
    ] {
        if !ok {
            reasons.push(reason);
        }
    }
    Ok((reasons, gap))
}
pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    *code = 3;
    ensure!(args.stdin);
    let mut buf = Vec::new();
    std::io::stdin().take(4097).read_to_end(&mut buf)?;
    ensure!(buf.len() <= 4096);
    let s: Snapshot = serde_json::from_slice(&buf)?;
    let (reasons, gap) = evaluate(&s)?;
    let ready = reasons.is_empty();
    println!(
        "{}",
        serde_json::json!({"schema":"pgchangeproof.ha-check/1","eligible":ready,
        "reasons":reasons,"remaining_bytes":gap,"admission":false})
    );
    Ok(if ready { 0 } else { 1 })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn segment_boundary() {
        assert_eq!(lsn("1/0").unwrap() - lsn("0/FFFFFFFF").unwrap(), 1);
        assert_eq!(lsn("FFFFFFFF/ffffffff").unwrap(), u64::MAX);
    }
    #[test]
    fn invalid_positions() {
        for s in [
            "0/0",
            "1/",
            "/A",
            "A/+1",
            "1/FFFFFFFFF",
            "0/1/1",
            "A/ 3",
            "0x1/D",
        ] {
            assert!(lsn(s).is_err());
        }
    }
}

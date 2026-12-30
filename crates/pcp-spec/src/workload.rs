use super::*;
#[derive(Serialize, Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Workload {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub profile_keys: Vec<u32>,
    pub clients: u32,
    pub seed: u64,
    pub warmup: u32,
    pub deadline_ms: u32,
    pub query_timeout_ms: u32,
    pub poll_ms: u32,
    pub cooldown_ms: u32,
    pub extra: Vec<Probe>,
}
#[derive(Serialize, Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Probe {
    pub id: String,
    pub file: String,
}
impl Workload {
    pub fn valid(&self, n: u32) -> bool {
        (1..=8).contains(&self.clients)
            && (1..=100).contains(&self.warmup)
            && (1..=60000).contains(&self.deadline_ms)
            && (10..=10000).contains(&self.query_timeout_ms)
            && (5..=100).contains(&self.poll_ms)
            && self.cooldown_ms <= 2000
            && self.extra.len() <= 3
            && n <= 5000
    }
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(
    tag = "type",
    content = "value",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum Scalar {
    Int64(i64),
    Boolean(bool),
    Text(String),
    Decimal(String),
    Utc(String),
}
impl Scalar {
    pub fn valid(&self) -> bool {
        match self {
            Self::Text(s) => s.len() <= 512 && !s.contains('\0'),
            Self::Decimal(s) => {
                let val = s.strip_prefix('-').unwrap_or(s);
                val.len() <= 65
                    && val.split('.').count() <= 2
                    && val
                        .split('.')
                        .all(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()))
            }
            Self::Utc(s) => {
                s.len() == 20
                    && s.bytes().enumerate().all(|(i, b)| match i {
                        4 | 7 => b == b'-',
                        10 => b == b'T',
                        13 | 16 => b == b':',
                        19 => b == b'Z',
                        _ => b.is_ascii_digit(),
                    })
            }
            _ => true,
        }
    }
}
#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Traffic {
    pub window: Window,
    pub attempts: Vec<u32>,
    pub timeouts: u32,
    pub unissued: u32,
    pub duration_us: u64,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Series {
    pub id: String,
    pub baseline: Traffic,
    pub during: Traffic,
    pub post: Traffic,
}
#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Wait {
    pub reader: u32,
    pub writer_polls: u32,
    pub max_us: u64,
    pub mode: Option<String>,
    pub kind: Option<String>,
    pub relation: Option<String>,
    pub event: Option<String>,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LoadEvidence {
    pub clients: u32,
    pub seed: u64,
    pub poll_ms: u32,
    pub missed_ticks: u64,
    pub waits: Vec<Wait>,
    pub cases: Vec<Series>,
}
impl LoadEvidence {
    pub fn valid(&self, samples: u32, success: bool) -> bool {
        let n = self.clients as usize;
        if !(1..=8).contains(&n)
            || !(1..=4).contains(&self.cases.len())
            || !(5..=100).contains(&self.poll_ms)
            || self.waits.len() != n
            || self
                .waits
                .iter()
                .enumerate()
                .any(|(i, w)| w.reader as usize != i + 1)
        {
            return false;
        }
        let mut ids = std::collections::HashSet::new();
        self.cases.iter().all(|c| {
            if !ids.insert(&c.id) {
                return false;
            }
            [&c.baseline, &c.during, &c.post]
                .into_iter()
                .enumerate()
                .all(|(i, x)| {
                    let total = x.attempts.iter().map(|&a| u64::from(a)).sum::<u64>();
                    let expected = if i == 2 && !success { 0 } else { samples };
                    x.attempts.len() == n
                        && total == x.window.us.len() as u64 + u64::from(x.window.errors)
                        && x.timeouts <= x.window.errors
                        && if i == 1 {
                            x.unissued == 0 && total <= 40000
                        } else {
                            total + u64::from(x.unissued) == u64::from(expected)
                                && (x.unissued == 0 || x.window.truncated)
                        }
                })
        })
    }
}
impl Evidence {
    pub fn check_workload(&self) -> bool {
        let Some(w) = &self.workload else {
            return self.schema != ADVANCED && self.policy.max_regression_bps.is_none();
        };
        self.schema == ADVANCED
            && self.policy.max_regression_bps.is_some()
            && w.valid(self.samples, self.migration_sqlstate.is_none())
            && w.cases[0].id == "primary"
            && w.cases.iter().all(|c| {
                !c.id.is_empty()
                    && c.id.len() <= 63
                    && c.id
                        .bytes()
                        .all(|b| b == 95 || b.is_ascii_digit() || b.is_ascii_lowercase())
            })
            && w.cases[0].baseline.window == self.baseline
            && w.cases[0].during.window == self.during
            && w.cases[0].post.window == self.post
            && w.waits.iter().map(|x| x.max_us).max() == Some(self.locks.max_wait_us)
            && w.waits.iter().all(|x| x.writer_polls <= self.locks.polls)
            && self.locks.blocked_polls <= self.locks.polls
    }
}

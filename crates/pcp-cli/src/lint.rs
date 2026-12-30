//! Static SQL and execution-plan risk linter.
//! Tokenizes SQL without comments or string constants and never echoes raw SQL tokens or identifiers.
use crate::experiment;
use anyhow::Result;
use pcp_spec::{Execution, Mode};
use serde_json::{Value, json};
use std::path::PathBuf;

#[derive(clap::Args)]
pub struct LintArgs {
    /// Plan JSON file to validate and lint statically without opening PostgreSQL.
    #[arg(long)]
    plan: PathBuf,
    /// Exit with code 1 if any warning (not only error) is reported.
    #[arg(long)]
    strict: bool,
}

pub(crate) const NO_TRANSACTION: &str = "concurrent_in_transaction";
pub(crate) const DESTRUCTIVE: &str = "destructive_ddl";
pub(crate) const EXCLUSIVE: &str = "exclusive_lock_ddl";

/// Stands in for any quoted identifier. It can never equal a keyword.
const QUOTED: &str = "\"";

fn word(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b == b'$' || b > 127
}

/// Skip a quoted run that starts at `i`. A doubled quote continues the run.
fn quoted(bytes: &[u8], mut i: usize, backslash: bool) -> usize {
    let quote = bytes[i];
    i += 1;
    while i < bytes.len() {
        if backslash && bytes[i] == b'\\' {
            i += 2;
        } else if bytes[i] != quote {
            i += 1;
        } else if bytes.get(i + 1) == Some(&quote) {
            i += 2;
        } else {
            return i + 1;
        }
    }
    bytes.len()
}

/// Split SQL into statements of uppercase words and single punctuation bytes. Comments and
/// string constants disappear. Quoted identifiers keep their position without their text.
fn statements(sql: &str) -> Vec<Vec<String>> {
    let bytes = sql.as_bytes();
    let mut out = vec![Vec::new()];
    let mut i = 0usize;
    while i < bytes.len() {
        let rest = &bytes[i..];
        let current = out.last_mut().expect("one statement");
        if rest.starts_with(b"--") {
            i += rest
                .iter()
                .position(|b| matches!(b, b'\n' | b'\r'))
                .unwrap_or(rest.len());
        } else if rest.starts_with(b"/*") {
            let mut depth = 1usize;
            i += 2;
            while i < bytes.len() && depth > 0 {
                if bytes[i..].starts_with(b"/*") {
                    depth += 1;
                    i += 2;
                } else if bytes[i..].starts_with(b"*/") {
                    depth -= 1;
                    i += 2;
                } else {
                    i += 1;
                }
            }
        } else if rest[0] == b'\'' {
            i = quoted(bytes, i, false);
        } else if matches!(rest[0], b'e' | b'E') && rest.get(1) == Some(&b'\'') {
            i = quoted(bytes, i + 1, true);
        } else if rest[0] == b'"' {
            i = quoted(bytes, i, false);
            current.push(QUOTED.into());
        } else if rest[0] == b'$' {
            // A tag cannot start with a digit. Otherwise this is a positional parameter.
            let tag = rest[1..]
                .iter()
                .position(|b| !word(*b) || *b == b'$')
                .filter(|n| rest[1 + n] == b'$' && !rest[1].is_ascii_digit())
                .map(|n| &rest[..n + 2]);
            i += match tag {
                Some(tag) => rest[tag.len()..]
                    .windows(tag.len())
                    .position(|w| w == tag)
                    .map_or(rest.len(), |n| n + 2 * tag.len()),
                None => 1,
            };
        } else if word(rest[0]) {
            // Identifiers may contain a dollar sign, which never opens a constant here.
            let n = rest.iter().position(|b| !word(*b)).unwrap_or(rest.len());
            current.push(String::from_utf8_lossy(&rest[..n]).to_ascii_uppercase());
            i += n;
        } else {
            if rest[0] == b';' {
                out.push(Vec::new());
            } else if !rest[0].is_ascii_whitespace() {
                current.push(char::from(rest[0]).to_string());
            }
            i += 1;
        }
    }
    out.retain(|s| !s.is_empty());
    out
}

/// Match rules on token boundaries. The text inside DO blocks and function bodies is not parsed.
fn sql_rules(sql: &str, transaction: bool) -> Vec<&'static str> {
    let (mut blocked, mut destructive, mut exclusive) = (false, false, false);
    for tokens in statements(sql) {
        let t: Vec<&str> = tokens.iter().map(String::as_str).collect();
        let at = |i: usize| t.get(i).copied().unwrap_or_default();
        let has = |w: &str| t.contains(&w);
        let concurrent = has("CONCURRENTLY");
        let table = at(0) == "ALTER" && (at(1) == "TABLE" || at(2) == "TABLE");
        blocked |= match at(0) {
            "VACUUM" => true,
            "CLUSTER" => t.len() == 1,
            // REFRESH MATERIALIZED VIEW CONCURRENTLY is legal inside a transaction.
            "CREATE" | "DROP" => {
                concurrent && has("INDEX") || matches!(at(1), "DATABASE" | "TABLESPACE")
            }
            "REINDEX" => concurrent || has("DATABASE") || has("SYSTEM") || has("SCHEMA"),
            "ALTER" => at(1) == "SYSTEM" || table && concurrent && has("DETACH"),
            _ => false,
        };
        destructive |= match at(0) {
            "TRUNCATE" => true,
            "DROP" => matches!(
                at(1),
                "TABLE" | "SCHEMA" | "DATABASE" | "MATERIALIZED" | "OWNED" | "FOREIGN"
            ),
            // COLUMN is optional. Dropping a default or a constraint keeps the stored rows.
            "ALTER" => {
                table
                    && t.windows(2).any(|w| {
                        w[0] == "DROP"
                            && !matches!(
                                w[1],
                                "CONSTRAINT" | "DEFAULT" | "NOT" | "IDENTITY" | "EXPRESSION"
                            )
                    })
            }
            _ => false,
        };
        exclusive |= match at(0) {
            "VACUUM" => has("FULL"),
            "CLUSTER" | "LOCK" => true,
            "ALTER" => {
                table
                    && (t.windows(3).any(|w| w == ["SET", "NOT", "NULL"])
                        || has("ALTER") && has("TYPE") && t[1..].contains(&"ALTER"))
            }
            _ => false,
        };
    }
    [
        (transaction && blocked, NO_TRANSACTION),
        (destructive, DESTRUCTIVE),
        (exclusive, EXCLUSIVE),
    ]
    .into_iter()
    .filter_map(|(hit, rule)| hit.then_some(rule))
    .collect()
}

pub(crate) fn lint_steps(
    steps: &[String],
    execution: &Execution,
    samples: u32,
    min_samples: u32,
) -> Vec<Value> {
    findings(steps, execution, samples, min_samples, sql_rules)
}

/// Recompute the rules that an engine before 2.4.0 stored in its signed receipt.
pub(crate) fn legacy_steps(
    steps: &[String],
    execution: &Execution,
    samples: u32,
    min_samples: u32,
) -> Vec<Value> {
    findings(
        steps,
        execution,
        samples,
        min_samples,
        crate::lint_legacy::sql_rules,
    )
}

fn findings(
    steps: &[String],
    execution: &Execution,
    samples: u32,
    min_samples: u32,
    classify: fn(&str, bool) -> Vec<&'static str>,
) -> Vec<Value> {
    let mut findings = Vec::new();
    let mut report = |rule: &str, severity: &str, step: Value, detail: &str| {
        findings.push(json!({"rule": rule, "severity": severity, "step": step, "detail": detail}));
    };
    for (idx, (sql, mode)) in steps.iter().zip(&execution.modes).enumerate() {
        let ordinal = idx + 1;
        let rules = classify(sql, *mode == Mode::Transaction);
        if rules.contains(&NO_TRANSACTION) {
            report(
                NO_TRANSACTION,
                "error",
                json!(ordinal),
                "statement requires autocommit mode outside a transaction block",
            );
        }
        if ordinal < steps.len() && *mode == Mode::Autocommit {
            report(
                "non_atomic_prefix",
                "warning",
                json!(ordinal),
                "autocommit step commits permanently before subsequent steps complete",
            );
        }
        if rules.contains(&DESTRUCTIVE) {
            report(
                DESTRUCTIVE,
                "warning",
                json!(ordinal),
                "destructive DDL may permanently remove schema or row data",
            );
        }
        if rules.contains(&EXCLUSIVE) {
            report(
                EXCLUSIVE,
                "warning",
                json!(ordinal),
                "operation may acquire long ACCESS EXCLUSIVE table locks",
            );
        }
    }
    if samples < min_samples {
        report(
            "insufficient_planned_samples",
            "warning",
            Value::Null,
            "planned samples are below policy min_samples and will yield inconclusive",
        );
    }
    findings
}

pub fn run(args: LintArgs, _code: &mut u8) -> Result<u8> {
    let inputs = experiment::Inputs::load(&args.plan)?;
    let steps = inputs.steps();
    let execution = inputs
        .plan
        .execution
        .clone()
        .unwrap_or_else(|| Execution::atomic(steps.len()));
    let findings = lint_steps(
        steps,
        &execution,
        inputs.plan.samples,
        inputs.plan.policy.min_samples,
    );
    let errors = findings.iter().filter(|f| f["severity"] == "error").count();
    let warnings = findings
        .iter()
        .filter(|f| f["severity"] == "warning")
        .count();
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.lint/1",
            "valid": true,
            "plan_schema": inputs.plan.schema,
            "input_sha256": inputs.digest,
            "steps": steps.len(),
            "errors": errors,
            "warnings": warnings,
            "findings": findings
        })
    );
    Ok(if errors > 0 || (args.strict && warnings > 0) {
        1
    } else {
        0
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ignores_comments_and_string_literals() {
        let sql = "-- CREATE INDEX CONCURRENTLY foo ON bar(a);\n\
                   /* nested /* VACUUM FULL; */ DROP TABLE secret; */\n\
                   SELECT 'DROP TABLE accounts', $tag$TRUNCATE orders;$tag$;";
        let ex = Execution::atomic(1);
        let findings = lint_steps(&[sql.into()], &ex, 200, 150);
        assert!(findings.is_empty(), "unexpected findings: {findings:?}");
    }

    #[test]
    fn flags_concurrent_in_transaction_but_allows_autocommit() {
        let sql = "CREATE UNIQUE INDEX CONCURRENTLY idx_x ON public.t (id);";
        let tx = Execution {
            modes: vec![Mode::Transaction],
            statement_timeout_ms: 8000,
            lock_timeout_ms: 3000,
        };
        let f_tx = lint_steps(&[sql.into()], &tx, 200, 150);
        assert!(
            f_tx.iter()
                .any(|f| f["rule"] == "concurrent_in_transaction" && f["severity"] == "error")
        );

        let ac = Execution {
            modes: vec![Mode::Autocommit],
            statement_timeout_ms: 8000,
            lock_timeout_ms: 3000,
        };
        let f_ac = lint_steps(&[sql.into()], &ac, 200, 150);
        assert!(f_ac.iter().all(|f| f["severity"] != "error"));
    }

    #[test]
    fn flags_non_atomic_prefix_and_insufficient_samples() {
        let steps = vec![
            "UPDATE public.a SET x = 1;".into(),
            "ALTER TABLE public.a ALTER COLUMN x SET NOT NULL;".into(),
        ];
        let ex = Execution {
            modes: vec![Mode::Autocommit, Mode::Transaction],
            statement_timeout_ms: 8000,
            lock_timeout_ms: 3000,
        };
        let findings = lint_steps(&steps, &ex, 120, 150);
        let rules: Vec<&str> = findings.iter().filter_map(|f| f["rule"].as_str()).collect();
        assert!(rules.contains(&"non_atomic_prefix"));
        assert!(rules.contains(&"exclusive_lock_ddl"));
        assert!(rules.contains(&"insufficient_planned_samples"));
    }

    #[test]
    fn token_boundaries_do_not_hide_statements() {
        let cases: [(&str, &[&str]); 24] = [
            (r"SELECT E'it\'s'; DROP TABLE a; SELECT 'x'", &[DESTRUCTIVE]),
            (r"SELECT 'c:\'; DROP TABLE a; SELECT 'x'", &[DESTRUCTIVE]),
            ("SELECT \"it's\" FROM a; DROP TABLE b", &[DESTRUCTIVE]),
            ("SELECT \"--\" FROM a; DROP TABLE b", &[DESTRUCTIVE]),
            ("SELECT 1 AS a$b$; DROP TABLE a", &[DESTRUCTIVE]),
            ("SELECT $1; DROP TABLE a", &[DESTRUCTIVE]),
            ("DROP/**/TABLE a", &[DESTRUCTIVE]),
            ("-- note\rDROP TABLE a", &[DESTRUCTIVE]),
            ("ALTER TABLE a DROP memo", &[DESTRUCTIVE]),
            ("ALTER TABLE a DROP IF EXISTS memo", &[DESTRUCTIVE]),
            ("DROP SCHEMA app CASCADE", &[DESTRUCTIVE]),
            ("DROP MATERIALIZED VIEW v", &[DESTRUCTIVE]),
            ("CREATE TABLE b(); TRUNCATE\"b\"", &[DESTRUCTIVE]),
            ("SELECT 1; VACUUM(FULL) a", &[NO_TRANSACTION, EXCLUSIVE]),
            ("CREATE DATABASE x", &[NO_TRANSACTION]),
            ("LOCK a", &[EXCLUSIVE]),
            ("ALTER TABLE a ALTER n TYPE bigint", &[EXCLUSIVE]),
            ("REFRESH MATERIALIZED VIEW CONCURRENTLY v", &[]),
            ("SELECT 1 AS \"DROP TABLE x\"", &[]),
            ("ALTER TABLE a ALTER n DROP DEFAULT", &[]),
            ("ALTER TABLE a DROP CONSTRAINT c", &[]),
            ("SELECT date_truncate (n) FROM mycluster c", &[]),
            ("SELECT $x$DROP TABLE a;$x$", &[]),
            ("SELECT 'DROP TABLE a", &[]),
        ];
        for (sql, expected) in cases {
            assert_eq!(sql_rules(sql, true), expected, "{sql}");
        }
        assert!(sql_rules("DROP INDEX CONCURRENTLY i", false).is_empty());
    }

    #[test]
    fn malformed_input_terminates() {
        for sql in [
            "$",
            "$a",
            "$$",
            "$a$",
            "'",
            "\"",
            "/*",
            "E'\\",
            "\u{e9}$\u{e9}$",
            "--",
            ";;",
        ] {
            sql_rules(sql, true);
        }
    }

    #[test]
    fn recorded_receipts_keep_their_original_rules() {
        let ex = Execution::atomic(1);
        let sql = ["ALTER TABLE a DROP memo".to_string()];
        assert!(legacy_steps(&sql, &ex, 200, 150).is_empty());
        assert_eq!(lint_steps(&sql, &ex, 200, 150).len(), 1);
    }
}

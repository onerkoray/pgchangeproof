//! Frozen 1.2.0 through 2.3.0 rule matching. Recorded receipts store its output, so their
//! input binding must be recomputed with the same behavior. New plans use `lint` instead.

/// Strip `--` line comments, nested `/* */` block comments, `'...'` strings, and `$tag$...$tag$`
/// dollar-quoted strings, then uppercase and collapse ASCII whitespace.
fn sanitize_sql(sql: &str) -> String {
    let bytes = sql.as_bytes();
    let len = bytes.len();
    let mut i = 0usize;
    let mut out = String::with_capacity(len);
    let mut last_space = true;
    let push_space = |s: &mut String, last: &mut bool| {
        if !*last {
            s.push(' ');
            *last = true;
        }
    };

    while i < len {
        // Line comment: -- ...\n
        if bytes[i] == b'-' && i + 1 < len && bytes[i + 1] == b'-' {
            i += 2;
            while i < len && bytes[i] != b'\n' {
                i += 1;
            }
            push_space(&mut out, &mut last_space);
            continue;
        }
        // Nested block comment: /* ... */
        if bytes[i] == b'/' && i + 1 < len && bytes[i + 1] == b'*' {
            i += 2;
            let mut depth = 1usize;
            while i < len && depth > 0 {
                if bytes[i] == b'/' && i + 1 < len && bytes[i + 1] == b'*' {
                    depth += 1;
                    i += 2;
                } else if bytes[i] == b'*' && i + 1 < len && bytes[i + 1] == b'/' {
                    depth -= 1;
                    i += 2;
                } else {
                    i += 1;
                }
            }
            push_space(&mut out, &mut last_space);
            continue;
        }
        // Single-quoted string literal (handles doubled '' escapes)
        if bytes[i] == b'\'' {
            i += 1;
            while i < len {
                if bytes[i] == b'\'' {
                    if i + 1 < len && bytes[i + 1] == b'\'' {
                        i += 2;
                    } else {
                        i += 1;
                        break;
                    }
                } else {
                    i += 1;
                }
            }
            push_space(&mut out, &mut last_space);
            continue;
        }
        // Dollar-quoted literal: $tag$...$tag$
        if bytes[i] == b'$' {
            let mut j = i + 1;
            while j < len
                && (bytes[j].is_ascii_alphanumeric() || bytes[j] == b'_' || bytes[j] > 127)
            {
                j += 1;
            }
            if j < len && bytes[j] == b'$' {
                let tag = &bytes[i..=j];
                let mut k = j + 1;
                let mut closed = false;
                while k + tag.len() <= len {
                    if &bytes[k..k + tag.len()] == tag {
                        i = k + tag.len();
                        closed = true;
                        break;
                    }
                    k += 1;
                }
                if !closed {
                    i = len;
                }
                push_space(&mut out, &mut last_space);
                continue;
            }
        }
        let ch = bytes[i];
        if ch.is_ascii_whitespace() {
            push_space(&mut out, &mut last_space);
        } else {
            out.push(ch.to_ascii_uppercase() as char);
            last_space = false;
        }
        i += 1;
    }
    if out.ends_with(' ') {
        out.pop();
    }
    out
}

fn contains_vacuum_statement(norm: &str) -> bool {
    for raw_stmt in norm.split(';') {
        let stmt = raw_stmt.trim();
        if (stmt == "VACUUM" || stmt.starts_with("VACUUM ")) && !stmt.starts_with("EXPLAIN ") {
            return true;
        }
    }
    false
}

pub(crate) fn sql_rules(sql: &str, transaction: bool) -> Vec<&'static str> {
    let norm = sanitize_sql(sql);
    let mut found = Vec::new();
    if transaction && (norm.contains(" CONCURRENTLY") || contains_vacuum_statement(&norm)) {
        found.push(crate::lint::NO_TRANSACTION);
    }
    if norm.contains("DROP TABLE") || norm.contains("DROP COLUMN") || norm.contains("TRUNCATE ") {
        found.push(crate::lint::DESTRUCTIVE);
    }
    if norm.contains("VACUUM FULL")
        || norm.contains("CLUSTER ")
        || norm.contains("LOCK TABLE")
        || norm.contains("SET NOT NULL")
    {
        found.push(crate::lint::EXCLUSIVE);
    }
    found
}

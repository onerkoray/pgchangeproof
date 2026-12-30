//! Evaluate only typed, single-cell predicates. No raw result leaves the connection.
use pcp_spec::{Contract, Scalar};
use postgres::{Client, types::Type};
pub fn assertions(c: &mut Client, queries: &[String], spec: &[Contract]) -> Vec<Option<bool>> {
    queries
        .iter()
        .zip(spec)
        .map(|(q, s)| {
            let stmt = c.prepare(q).ok()?;
            if stmt.columns().len() != 1 || !stmt.params().is_empty() {
                return None;
            }
            let ty = stmt.columns()[0].type_();
            let one = || c.query_one(&stmt, &[]).ok();
            match &s.expected {
                None if ty == &Type::BOOL => {
                    let mut one = one;
                    one()?.try_get::<_, bool>(0).ok()
                }
                Some(Scalar::Boolean(v)) if ty == &Type::BOOL => {
                    let mut one = one;
                    Some(one()?.try_get::<_, bool>(0).ok()? == *v)
                }
                Some(Scalar::Int64(v)) if ty == &Type::INT8 => {
                    let mut one = one;
                    Some(one()?.try_get::<_, i64>(0).ok()? == *v)
                }
                Some(Scalar::Text(v)) if ty == &Type::TEXT => {
                    let mut one = one;
                    Some(one()?.try_get::<_, String>(0).ok()? == *v)
                }
                Some(Scalar::Decimal(v)) if ty == &Type::NUMERIC => equals(c, q, v, "numeric"),
                Some(Scalar::Utc(v)) if ty == &Type::TIMESTAMPTZ => equals(c, q, v, "timestamptz"),
                _ => None,
            }
        })
        .collect()
}
fn equals(c: &mut Client, sql: &str, v: &str, ty: &str) -> Option<bool> {
    let q = sql.trim_end().trim_end_matches(';');
    let query = format!("SELECT v = $1::text::{ty} FROM ({q}) AS measured(v)");
    c.query_one(&query, &[&v]).ok()?.try_get(0).ok()
}

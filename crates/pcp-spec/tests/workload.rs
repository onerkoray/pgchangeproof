use pcp_spec::*;
#[test]
fn exact_and_typed() {
    for value in ["-0.004", "1.2", "9007199254740993", "0"] {
        assert!(Scalar::Decimal(value.into()).valid())
    }
    for value in ["nan", "+1", "0.", "1e5", ".3", "1,500", "-", "1.2.3"] {
        assert!(!Scalar::Decimal(value.into()).valid())
    }
    assert!(Scalar::Utc("2026-01-01T00:00:00Z".into()).valid());
    assert!(!Scalar::Utc("2026-01-01T00:00:00".into()).valid());
}
#[test]
fn invalid_schedule_rejected() {
    let mut w = Workload {
        profile_keys: vec![],
        clients: 4,
        seed: 0,
        warmup: 1,
        deadline_ms: 100,
        query_timeout_ms: 200,
        poll_ms: 10,
        cooldown_ms: 0,
        extra: vec![],
    };
    assert!(w.valid(120));
    assert!(!w.valid(5001));
    w.clients = 9;
    assert!(!w.valid(120));
    w.clients = 1;
    w.query_timeout_ms = 0;
    assert!(!w.valid(120));
}

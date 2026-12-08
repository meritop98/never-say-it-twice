use crate::parse::Row;

pub fn fmt_height(cm: i32) -> String {
    format!("{:.1} m", cm as f64 / 100.0)
}

pub fn render(rows: &[Row]) -> String {
    let mut out = String::new();
    for r in rows {
        out.push_str(&format!("{}  {}\n", r.time, fmt_height(r.height_cm)));
    }
    out
}

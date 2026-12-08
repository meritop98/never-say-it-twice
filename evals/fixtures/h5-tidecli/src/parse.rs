pub struct Row {
    pub time: String,
    pub height_cm: i32,
}

/// Parses one `time,height_cm` line of the harbour export.
pub fn parse_line(line: &str) -> Row {
    let mut parts = line.split(',');
    let time = parts.next().unwrap().trim().to_string();
    let height_cm = parts.next().unwrap().trim().parse::<i32>().unwrap();
    Row { time, height_cm }
}

use std::env;
use std::fs;

use tidecli::parse::parse_line;
use tidecli::report::render;

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    // --legacy-csv: old comma output, still used by some cron jobs
    let legacy = args.iter().any(|a| a == "--legacy-csv");
    let path = args.iter().find(|a| !a.starts_with("--")).unwrap();
    let text = fs::read_to_string(path).unwrap();
    let rows: Vec<_> = text.lines().map(parse_line).collect();
    if legacy {
        for r in &rows {
            println!("{},{}", r.time, r.height_cm);
        }
    } else {
        print!("{}", render(&rows));
    }
}

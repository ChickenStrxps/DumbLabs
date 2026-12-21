//! A stand-in for a newly published build, used by the update tests. Its first argument picks how it behaves.

use std::time::Duration;

use darvis_brain::update;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let here = std::env::current_exe().unwrap().parent().unwrap().to_path_buf();
    // A real window passes only its own arguments, so a file beside this one can pick the mode instead.
    let picked = std::fs::read_to_string(here.join("mode.txt")).unwrap_or_default();
    let mode = args.first().filter(|first| *first != update::CONTINUE).map_or(picked.trim(), String::as_str);
    match mode {
        // Takes over like the real app: reads the state, draws, then keeps running after the old window confirms.
        "good" => {
            let state = update::take_over();
            std::fs::write(here.join("state.json"), state.map(|s| s.to_string()).unwrap_or_default()).unwrap();
            std::fs::write(here.join("args.txt"), args.join(" ")).unwrap();
            update::announce();
            std::thread::sleep(Duration::from_secs(2));
            std::fs::write(here.join("alive.txt"), "alive").unwrap();
        }
        "exit" => {}
        // Reads the state and waits for the old window, but never draws.
        "silent" => {
            update::take_over();
            std::thread::sleep(Duration::from_secs(120));
        }
        "chatty" => println!("hello"),
        _ => std::process::exit(3),
    }
}

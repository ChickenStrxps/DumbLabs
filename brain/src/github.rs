//! Import hosted activity through GitHub's API and display only verified records.

use std::path::Path;
use std::process::{Command, Stdio};

use crate::store::{Report, Store};

pub fn load(run: u64, checkout: &Path) -> Result<Report, String> {
    let mut python = Command::new(if cfg!(windows) { "python" } else { "python3" });
    python
        .current_dir(checkout)
        .args(["-B", "brain/github_activity.py", &run.to_string()])
        .stdin(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        python.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let output = python.output().map_err(|_| "Could not start the activity importer with Python.")?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).trim().to_owned());
    }
    Store::hosted_report(run, &output.stdout).map_err(str::to_owned)
}

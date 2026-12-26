use std::env;
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};

fn check_python(bin: &str, prefix_args: &[&str]) -> bool {
    Command::new(bin)
        .args(prefix_args)
        .args(["-c", "import requests, PIL"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

fn find_python() -> Option<(String, Vec<&'static str>)> {
    if let Ok(local_app) = env::var("LOCALAPPDATA") {
        let py312 = PathBuf::from(local_app)
            .join("Programs")
            .join("Python")
            .join("Python312")
            .join("python.exe");
        if py312.exists() {
            let s = py312.to_string_lossy().into_owned();
            if check_python(&s, &[]) {
                return Some((s, vec![]));
            }
        }
    }

    if check_python("py", &["-3"]) {
        return Some(("py".to_string(), vec!["-3"]));
    }
    if check_python("python", &[]) {
        return Some(("python".to_string(), vec![]));
    }
    None
}

fn pause_on_error() {
    eprintln!("\nPremi INVIO per chiudere...");
    let _ = io::stdin().read(&mut [0u8; 1]);
}

fn resolve_app_dir() -> PathBuf {
    env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn main() -> ExitCode {
    let app_dir = resolve_app_dir();
    let script = app_dir.join("mangads_store_server.py");

    if !script.exists() {
        eprintln!("[ERRORE] File non trovato: {}", script.display());
        pause_on_error();
        return ExitCode::from(1);
    }

    let Some((py_bin, py_args)) = find_python() else {
        eprintln!("[ERRORE] Nessun Python con requests/Pillow trovato.");
        pause_on_error();
        return ExitCode::from(1);
    };

    let extra_args: Vec<String> = env::args().skip(1).collect();
    let status = Command::new(&py_bin)
        .args(&py_args)
        .arg(&script)
        .args(&extra_args)
        .current_dir(&app_dir)
        .status();

    match status {
        Ok(st) if st.success() => ExitCode::SUCCESS,
        Ok(st) => {
            let code = st.code().unwrap_or(1);
            eprintln!("\n[ERRORE] Il server si e chiuso con codice {code}.");
            pause_on_error();
            ExitCode::from(code as u8)
        }
        Err(err) => {
            eprintln!("[ERRORE] Avvio fallito: {err}");
            pause_on_error();
            ExitCode::from(1)
        }
    }
}

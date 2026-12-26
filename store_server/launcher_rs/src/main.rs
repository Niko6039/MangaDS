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

fn ensure_root_shortcut(exe_path: &Path, app_dir: &Path) {
    if !cfg!(windows) {
        return;
    }
    let is_store_dir = app_dir
        .file_name()
        .and_then(|n| n.to_str())
        .map(|s| s.eq_ignore_ascii_case("store_server"))
        .unwrap_or(false);
    if !is_store_dir {
        return;
    }
    let Some(root_dir) = app_dir.parent() else {
        return;
    };
    let lnk_path = root_dir.join("MangaDS_Store.lnk");
    if lnk_path.exists() {
        return;
    }

    let esc = |p: &Path| p.to_string_lossy().replace('\'', "''");
    let ps_cmd = format!(
        "$ws = New-Object -ComObject WScript.Shell; \
         $s = $ws.CreateShortcut('{}'); \
         $s.TargetPath = '{}'; \
         $s.WorkingDirectory = '{}'; \
         $s.IconLocation = '{},0'; \
         $s.Save()",
        esc(&lnk_path),
        esc(exe_path),
        esc(app_dir),
        esc(exe_path),
    );
    let _ = Command::new("powershell")
        .args(["-NoProfile", "-WindowStyle", "Hidden", "-Command", &ps_cmd])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

fn pause_on_error() {
    eprintln!("\nPremi INVIO per chiudere...");
    let _ = io::stdin().read(&mut [0u8; 1]);
}

fn resolve_app_dir() -> (Option<PathBuf>, PathBuf) {
    let exe = env::current_exe().ok();
    let dir = exe
        .as_ref()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
    (exe, dir)
}

fn main() -> ExitCode {
    let (exe_opt, app_dir) = resolve_app_dir();
    if let Some(exe_path) = exe_opt.as_deref() {
        ensure_root_shortcut(exe_path, &app_dir);
    }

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

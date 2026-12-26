use std::env;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo:rerun-if-changed=icon.rc");
    println!("cargo:rerun-if-changed=icon.ico");

    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }

    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    let res_obj = out_dir.join("icon.res.o");

    let windres = [
        "windres",
        r"C:\msys64\ucrt64\bin\windres.exe",
    ]
    .into_iter()
    .find(|cmd| Command::new(cmd).arg("--version").output().is_ok());

    if let Some(bin) = windres {
        let ok = Command::new(bin)
            .args(["icon.rc", "-O", "coff", "-o"])
            .arg(&res_obj)
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        if ok {
            println!("cargo:rustc-link-arg-bins={}", res_obj.display());
        }
    }
}

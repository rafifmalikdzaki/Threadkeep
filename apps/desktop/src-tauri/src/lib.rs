use serde::Serialize;
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;
use tauri::Manager;

#[derive(Debug, Serialize)]
pub struct DesktopRuntimeConfig {
    pub api_url: String,
    pub platform: String,
    pub arch: String,
    pub app_version: String,
}

#[derive(Debug, Serialize)]
pub struct PortProbeResult {
    pub host_port: String,
    pub reachable: bool,
}

#[tauri::command]
fn get_desktop_runtime_config() -> DesktopRuntimeConfig {
    let api_url =
        std::env::var("THREADKEEP_API_URL").unwrap_or_else(|_| "http://127.0.0.1:8000".to_string());
    DesktopRuntimeConfig {
        api_url,
        platform: std::env::consts::OS.to_string(),
        arch: std::env::consts::ARCH.to_string(),
        app_version: env!("CARGO_PKG_VERSION").to_string(),
    }
}

#[tauri::command]
fn probe_tcp_endpoint(host_port: String) -> PortProbeResult {
    let reachable = host_port
        .parse::<SocketAddr>()
        .ok()
        .map(|addr| TcpStream::connect_timeout(&addr, Duration::from_millis(400)).is_ok())
        .unwrap_or(false);
    PortProbeResult {
        host_port,
        reachable,
    }
}

// A suggestion is never a path. Only the native dialog chooses the destination.
fn export_kind(name: &str, bytes: usize) -> Result<&'static str, &'static str> {
    if bytes > 1024 * 1024 {
        return Err("The export exceeds 1 MiB.");
    }
    if name.len() > 240
        || name.starts_with(['.', ' '])
        || name.contains(['/', '\\', ':', '<', '>', '"', '|', '?', '*'])
        || name.chars().any(char::is_control)
    {
        return Err("Choose a simple file name.");
    }
    match name.rsplit_once('.') {
        Some((_, "json")) => Ok("json"),
        Some((_, "py")) => Ok("py"),
        Some((_, "js")) => Ok("js"),
        _ => Err("Choose a JSON, Python or JavaScript file."),
    }
}

#[tauri::command]
async fn save_sandbox_file(
    window: tauri::Window,
    name: String,
    text: String,
) -> Result<(), &'static str> {
    let kind = export_kind(&name, text.len())?;
    let mut dialog = rfd::AsyncFileDialog::new()
        .set_parent(&window)
        .set_title("Save sandbox file")
        .add_filter("Sandbox file", &[kind])
        .set_file_name(name);
    let directory = window
        .path()
        .download_dir()
        .ok()
        .filter(|path| path.is_dir())
        .or_else(|| {
            window.path().home_dir().ok().map(|home| {
                let downloads = home.join("Downloads");
                if downloads.is_dir() {
                    downloads
                } else {
                    home
                }
            })
        });
    if let Some(directory) = directory {
        dialog = dialog.set_directory(directory);
    }
    let selection = dialog.save_file().await;
    if let Some(file) = selection {
        file.write(text.as_bytes())
            .await
            .map_err(|_| "Could not save this file. Try another location.")?;
    }
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_desktop_runtime_config,
            probe_tcp_endpoint,
            save_sandbox_file
        ])
        .run(tauri::generate_context!())
        .expect("error while running Threadkeep desktop application");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn runtime_config_returns_valid_defaults() {
        let cfg = get_desktop_runtime_config();
        assert!(cfg.api_url.starts_with("http"));
        assert_eq!(cfg.app_version, env!("CARGO_PKG_VERSION"));
    }

    #[test]
    fn export_accepts_bounded_text_and_rejects_paths() {
        assert_eq!(
            export_kind("score.threadkeep.json", 1024 * 1024),
            Ok("json")
        );
        assert_eq!(export_kind("check.py", 0), Ok("py"));
        assert_eq!(export_kind("queue.js", 42), Ok("js"));
        for name in [
            "sub/script.py",
            "..\\test.js",
            ".env",
            "C:test.py",
            "x.sh",
            "x\n.json",
        ] {
            assert!(export_kind(name, 3).is_err());
        }
        assert!(export_kind("result.json", 1024 * 1024 + 1).is_err());
    }

    #[test]
    fn probe_rejects_invalid_address() {
        let res = probe_tcp_endpoint("not-an-address".to_string());
        assert!(!res.reachable);
    }
}

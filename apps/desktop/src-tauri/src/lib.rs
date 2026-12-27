use serde::Serialize;
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_desktop_runtime_config,
            probe_tcp_endpoint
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
    fn probe_rejects_invalid_address() {
        let res = probe_tcp_endpoint("not-an-address".to_string());
        assert!(!res.reachable);
    }
}

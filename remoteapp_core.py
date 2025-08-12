#!/usr/bin/env python3
"""
RemoteApp Core Module
Base API and CLI functionality for Windows RemoteApp management
"""

import os
import sys
import json
import requests
import subprocess
import configparser
import argparse
from pathlib import Path
from typing import List, Dict, Optional, Union, Callable
from urllib.parse import urljoin
from dataclasses import dataclass, asdict
import threading
import time

@dataclass
class RemoteApp:
    """Data class for RemoteApp information"""
    name: str
    path: str
    status: str = ""
    command_line_setting: int = 0
    command_line_description: str = ""
    description: str = ""
    icon_path: str = ""
    icon_index: int = 0
    registry_key: str = ""
    
    def to_dict(self) -> dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict) -> 'RemoteApp':
        return cls(
            name=data.get('Name', ''),
            path=data.get('Path', ''),
            status=data.get('Status', ''),
            command_line_setting=data.get('CommandLineSetting', 0),
            command_line_description=data.get('CommandLineDescription', ''),
            description=data.get('Description', ''),
            icon_path=data.get('IconPath', ''),
            icon_index=data.get('IconIndex', 0),
            registry_key=data.get('RegistryKey', '')
        )

@dataclass
class AvailableApp:
    """Data class for available applications that can be added as RemoteApps"""
    name: str
    path: str
    version: str = ""
    publisher: str = ""
    install_location: str = ""
    
    def to_dict(self) -> dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict) -> 'AvailableApp':
        return cls(
            name=data.get('Name', ''),
            path=data.get('Path', ''),
            version=data.get('Version', ''),
            publisher=data.get('Publisher', ''),
            install_location=data.get('InstallLocation', '')
        )

@dataclass
class ServerStatus:
    """Server connection status information"""
    connected: bool
    host: str
    port: int
    last_check: float
    error_message: str = ""
    server_time: str = ""
    remote_app_support: bool = False
    is_admin: bool = False

class RemoteAppCore:
    """Core RemoteApp functionality - can be used as library or CLI"""
    
    def __init__(self, config_path: str = None, event_callback: Callable = None):
        """
        Initialize RemoteApp core
        
        Args:
            config_path: Path to config file (uses default if None)
            event_callback: Optional callback for events (message, level)
        """
        self.config_path = config_path or os.path.expanduser("~/.config/remoteapp/config.ini")
        self.config = configparser.ConfigParser()
        self.event_callback = event_callback
        self.apps_cache: List[RemoteApp] = []
        self.available_apps_cache: List[AvailableApp] = []
        self.server_status = ServerStatus(connected=False, host="", port=0, last_check=0)
        
        self.load_config()
    
    def log_event(self, message: str, level: str = 'info'):
        """Log an event - either to callback or stdout"""
        if self.event_callback:
            self.event_callback(message, level)
        else:
            # Simple CLI output with colors
            colors = {
                'info': '\033[0m',      # Default
                'success': '\033[92m',  # Green
                'error': '\033[91m',    # Red
                'warning': '\033[93m'   # Yellow
            }
            color = colors.get(level, colors['info'])
            reset = '\033[0m'
            print(f"{color}{message}{reset}")
    
    # Configuration Management
    def load_config(self) -> bool:
        """Load configuration from file"""
        try:
            if os.path.exists(self.config_path):
                self.config.read(self.config_path)
                return True
            else:
                self.create_default_config()
                return False
        except Exception as e:
            self.log_event(f"Failed to load config: {e}", 'error')
            return False
    
    def create_default_config(self):
        """Create default configuration file"""
        self.config['server'] = {
            'host': '192.168.1.100',
            'port': '8080',
            'api_token': '',
            'use_https': 'false',
            'timeout': '30'
        }
        self.config['rdp'] = {
            'username': '',
            'password': '',
            'domain': '',
            'port': '3389',
            'additional_flags': '+clipboard +drives +home-drive'
        }
        self.config['client'] = {
            'auto_refresh': 'true',
            'cache_apps': 'true',
            'check_interval': '30'
        }
        
        # Create directory and save
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        self.save_config()
        self.log_event(f"Created default config at {self.config_path}")
    
    def save_config(self) -> bool:
        """Save configuration to file"""
        try:
            with open(self.config_path, 'w') as f:
                self.config.write(f)
            return True
        except Exception as e:
            self.log_event(f"Failed to save config: {e}", 'error')
            return False
    
    def get_config(self, section: str, key: str, fallback: str = "") -> str:
        """Get configuration value"""
        return self.config.get(section, key, fallback=fallback)
    
    def set_config(self, section: str, key: str, value: str):
        """Set configuration value"""
        if section not in self.config:
            self.config[section] = {}
        self.config[section][key] = value
    
    # Network and Authentication
    def get_base_url(self) -> str:
        """Get base URL for API requests"""
        protocol = "https" if self.config.getboolean('server', 'use_https', fallback=False) else "http"
        host = self.config.get('server', 'host')
        port = self.config.get('server', 'port')
        return f"{protocol}://{host}:{port}"
    
    def get_headers(self) -> Dict[str, str]:
        """Get headers with API token"""
        token = self.config.get('server', 'api_token')
        return {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        }
    
    def get_timeout(self) -> int:
        """Get request timeout"""
        return self.config.getint('server', 'timeout', fallback=30)
    
    # API Endpoints Implementation
    
    def check_connection(self, timeout: int = 5) -> ServerStatus:
        """Check server status and capabilities (GET /api/status)"""
        try:
            url = urljoin(self.get_base_url(), '/api/status')
            response = requests.get(url, timeout=timeout)
            
            if response.status_code == 200:
                data = response.json()
                self.server_status = ServerStatus(
                    connected=True,
                    host=self.config.get('server', 'host'),
                    port=self.config.getint('server', 'port'),
                    last_check=time.time(),
                    server_time=data.get('Timestamp', ''),
                    remote_app_support=data.get('RemoteAppSupport', False),
                    is_admin=data.get('IsAdmin', False)
                )
                self.log_event("✓ Connected to server", 'success')
                if data.get('RemoteAppSupport'):
                    self.log_event("✓ RemoteApp support available", 'success')
                if data.get('IsAdmin'):
                    self.log_event("✓ Server running with admin privileges", 'success')
            else:
                self.server_status = ServerStatus(
                    connected=False,
                    host=self.config.get('server', 'host'),
                    port=self.config.getint('server', 'port'),
                    last_check=time.time(),
                    error_message=f"HTTP {response.status_code}"
                )
                self.log_event(f"✗ Server error: HTTP {response.status_code}", 'error')
        
        except requests.exceptions.RequestException as e:
            self.server_status = ServerStatus(
                connected=False,
                host=self.config.get('server', 'host'),
                port=self.config.getint('server', 'port'),
                last_check=time.time(),
                error_message=str(e)
            )
            self.log_event(f"✗ Connection failed: {e}", 'error')
        
        return self.server_status
    
    def fetch_available_apps(self, use_cache: bool = True) -> List[AvailableApp]:
        """Get list of available applications that can be added as RemoteApps (GET /api/installed)"""
        if use_cache and self.available_apps_cache and self.config.getboolean('client', 'cache_apps', fallback=True):
            return self.available_apps_cache
        
        try:
            self.log_event("Fetching available applications from server...")
            url = urljoin(self.get_base_url(), '/api/installed')
            response = requests.get(url, headers=self.get_headers(), timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                apps_data = data.get('AvailableApps', [])
                self.available_apps_cache = [AvailableApp.from_dict(app_data) for app_data in apps_data]
                self.log_event(f"✓ Loaded {len(self.available_apps_cache)} available applications", 'success')
                return self.available_apps_cache
            
            elif response.status_code == 401:
                self.log_event("✗ Authentication failed. Check API token.", 'error')
                return []
            
            else:
                self.log_event(f"✗ Failed to fetch available apps: HTTP {response.status_code}", 'error')
                return []
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Network error: {e}", 'error')
            return []
    
    def fetch_remoteapps(self, use_cache: bool = True) -> List[RemoteApp]:
        """Get list of all registered RemoteApps (GET /api/remoteapps)"""
        if use_cache and self.apps_cache and self.config.getboolean('client', 'cache_apps', fallback=True):
            return self.apps_cache
        
        try:
            self.log_event("Fetching registered RemoteApps from server...")
            url = urljoin(self.get_base_url(), '/api/remoteapps')
            response = requests.get(url, headers=self.get_headers(), timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success', False):
                    apps_data = data.get('RemoteApps', [])
                    self.apps_cache = [RemoteApp.from_dict(app_data) for app_data in apps_data]
                    self.log_event(f"✓ Loaded {len(self.apps_cache)} registered RemoteApps", 'success')
                    return self.apps_cache
                else:
                    self.log_event("✗ Server reported failure loading RemoteApps", 'error')
                    return []
            
            elif response.status_code == 401:
                self.log_event("✗ Authentication failed. Check API token.", 'error')
                return []
            
            else:
                self.log_event(f"✗ Failed to fetch RemoteApps: HTTP {response.status_code}", 'error')
                return []
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Network error: {e}", 'error')
            return []
    
    def install_software(self, installer_path: str) -> Dict[str, any]:
        """Create temporary RemoteApp for installer (POST /api/install)"""
        try:
            if not os.path.exists(installer_path):
                self.log_event(f"✗ Installer not found: {installer_path}", 'error')
                return {'Success': False, 'Message': 'Installer not found'}
            
            self.log_event(f"Creating temporary RemoteApp for installer: {os.path.basename(installer_path)}")
            
            url = urljoin(self.get_base_url(), '/api/install')
            payload = {'InstallerPath': installer_path}
            
            response = requests.post(url, headers=self.get_headers(), 
                                   json=payload, timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    temp_name = data.get('TemporaryRemoteAppName')
                    if temp_name:
                        self.log_event(f"  Temporary RemoteApp: {temp_name}", 'info')
                    return data
                else:
                    self.log_event(f"✗ Install failed: {data.get('Message')}", 'error')
                    return data
            else:
                error_msg = f"Install failed: HTTP {response.status_code}"
                self.log_event(f"✗ {error_msg}", 'error')
                return {'Success': False, 'Message': error_msg}
        
        except requests.exceptions.RequestException as e:
            error_msg = f"Install error: {e}"
            self.log_event(f"✗ {error_msg}", 'error')
            return {'Success': False, 'Message': error_msg}
    
    def kill_process(self, process_name: str = None, process_id: int = None) -> bool:
        """Terminate processes by name or process ID (POST /api/kill)"""
        try:
            if process_id:
                self.log_event(f"Killing process ID: {process_id}")
            elif process_name:
                self.log_event(f"Killing process: {process_name}")
            else:
                self.log_event("✗ No process name or ID specified", 'error')
                return False
            
            url = urljoin(self.get_base_url(), '/api/kill')
            payload = {}
            if process_name:
                payload['ProcessName'] = process_name
            if process_id:
                payload['ProcessId'] = process_id
            
            response = requests.post(url, headers=self.get_headers(), 
                                   json=payload, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    return True
                else:
                    self.log_event(f"✗ {data.get('Message')}", 'warning')
                    return False
            else:
                self.log_event(f"✗ Kill failed: HTTP {response.status_code}", 'error')
                return False
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Kill error: {e}", 'error')
            return False
    
    def sleep_server(self) -> bool:
        """Put the system to sleep (POST /api/power/sleep)"""
        try:
            self.log_event("Putting server to sleep...")
            
            url = urljoin(self.get_base_url(), '/api/power/sleep')
            response = requests.post(url, headers=self.get_headers(), 
                                   json={}, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    self.server_status.connected = False
                    return True
                else:
                    self.log_event(f"✗ Sleep failed: {data.get('Message')}", 'error')
                    return False
            else:
                self.log_event(f"✗ Sleep failed: HTTP {response.status_code}", 'error')
                return False
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Sleep error: {e}", 'error')
            return False
    
    def add_remoteapp(self, name: str, path: str, command_line_setting: int = 0, 
                     required_command_line: str = None, icon_path: str = None, 
                     icon_index: int = 0, description: str = None) -> Dict[str, any]:
        """Add an application to the RemoteApp registry (POST /api/remoteapps/add)"""
        try:
            self.log_event(f"Adding RemoteApp: {name}")
            
            url = urljoin(self.get_base_url(), '/api/remoteapps/add')
            payload = {
                'Name': name,
                'Path': path,
                'CommandLineSetting': command_line_setting
            }
            
            if required_command_line:
                payload['RequiredCommandLine'] = required_command_line
            if icon_path:
                payload['IconPath'] = icon_path
            if icon_index != 0:
                payload['IconIndex'] = icon_index
            if description:
                payload['Description'] = description
            
            response = requests.post(url, headers=self.get_headers(), 
                                   json=payload, timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    registry_key = data.get('RegistryKey')
                    if registry_key:
                        self.log_event(f"  Registry Key: {registry_key}", 'info')
                    # Clear apps cache to refresh on next fetch
                    self.apps_cache = []
                    return data
                else:
                    self.log_event(f"✗ Add RemoteApp failed: {data.get('Message')}", 'error')
                    return data
            else:
                error_msg = f"Add RemoteApp failed: HTTP {response.status_code}"
                self.log_event(f"✗ {error_msg}", 'error')
                return {'Success': False, 'Message': error_msg}
        
        except requests.exceptions.RequestException as e:
            error_msg = f"Add RemoteApp error: {e}"
            self.log_event(f"✗ {error_msg}", 'error')
            return {'Success': False, 'Message': error_msg}
    
    def generate_rdp_file(self, remote_app_name: str, server_address: str = None, 
                         username: str = None, port: int = None, 
                         output_path: str = None) -> Dict[str, any]:
        """Generate an RDP file for connecting to a specific RemoteApp (POST /api/remoteapps/rdp)"""
        try:
            if not server_address:
                server_address = self.config.get('server', 'host')
            if not username:
                username = self.config.get('rdp', 'username')
            if not port:
                port = self.config.getint('rdp', 'port', fallback=3389)
            
            self.log_event(f"Generating RDP file for RemoteApp: {remote_app_name}")
            
            url = urljoin(self.get_base_url(), '/api/remoteapps/rdp')
            payload = {
                'RemoteAppName': remote_app_name,
                'ServerAddress': server_address,
                'Port': port
            }
            
            if username:
                payload['Username'] = username
            if output_path:
                payload['OutputPath'] = output_path
            
            response = requests.post(url, headers=self.get_headers(), 
                                   json=payload, timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    rdp_path = data.get('RdpFilePath')
                    self.log_event(f"✓ RDP file generated: {rdp_path}", 'success')
                    return data
                else:
                    self.log_event(f"✗ RDP generation failed: {data.get('Message')}", 'error')
                    return data
            else:
                error_msg = f"RDP generation failed: HTTP {response.status_code}"
                self.log_event(f"✗ {error_msg}", 'error')
                return {'Success': False, 'Message': error_msg}
        
        except requests.exceptions.RequestException as e:
            error_msg = f"RDP generation error: {e}"
            self.log_event(f"✗ {error_msg}", 'error')
            return {'Success': False, 'Message': error_msg}
    
    def cleanup_temporary_remoteapp(self, temporary_remoteapp_name: str) -> bool:
        """Remove temporary RemoteApp (POST /api/remoteapps/cleanup)"""
        try:
            self.log_event(f"Cleaning up temporary RemoteApp: {temporary_remoteapp_name}")
            
            url = urljoin(self.get_base_url(), '/api/remoteapps/cleanup')
            payload = {'TemporaryRemoteAppName': temporary_remoteapp_name}
            
            response = requests.post(url, headers=self.get_headers(), 
                                   json=payload, timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    # Clear apps cache to refresh on next fetch
                    self.apps_cache = []
                    return True
                else:
                    self.log_event(f"✗ Cleanup failed: {data.get('Message')}", 'error')
                    return False
            else:
                self.log_event(f"✗ Cleanup failed: HTTP {response.status_code}", 'error')
                return False
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Cleanup error: {e}", 'error')
            return False
    
    def remove_remoteapp(self, name: str) -> bool:
        """Remove a RemoteApp from the Windows registry (DELETE /api/remoteapps/remove)"""
        try:
            self.log_event(f"Removing RemoteApp: {name}")
            
            url = urljoin(self.get_base_url(), '/api/remoteapps/remove')
            payload = {'Name': name}
            
            response = requests.delete(url, headers=self.get_headers(), 
                                     json=payload, timeout=self.get_timeout())
            
            if response.status_code == 200:
                data = response.json()
                if data.get('Success'):
                    self.log_event(f"✓ {data.get('Message')}", 'success')
                    # Clear apps cache to refresh on next fetch
                    self.apps_cache = []
                    return True
                else:
                    self.log_event(f"✗ Remove failed: {data.get('Message')}", 'error')
                    return False
            else:
                self.log_event(f"✗ Remove failed: HTTP {response.status_code}", 'error')
                return False
        
        except requests.exceptions.RequestException as e:
            self.log_event(f"✗ Remove error: {e}", 'error')
            return False
    
    # Utility Methods
    def find_apps(self, search_term: str, case_sensitive: bool = False, 
                 search_available: bool = False) -> List[Union[RemoteApp, AvailableApp]]:
        """Find apps matching search term"""
        if search_available:
            if not self.available_apps_cache:
                self.fetch_available_apps()
            apps_list = self.available_apps_cache
        else:
            if not self.apps_cache:
                self.fetch_remoteapps()
            apps_list = self.apps_cache
        
        if not search_term:
            return apps_list
        
        if not case_sensitive:
            search_term = search_term.lower()
        
        results = []
        for app in apps_list:
            if search_available:
                search_fields = [app.name, app.publisher, app.path]
            else:
                search_fields = [app.name, app.description, app.path]
            
            if not case_sensitive:
                search_fields = [field.lower() for field in search_fields]
            
            if any(search_term in field for field in search_fields):
                results.append(app)
        
        return results
    
    def get_app_by_name(self, name: str, search_available: bool = False) -> Optional[Union[RemoteApp, AvailableApp]]:
        """Get app by exact name match"""
        if search_available:
            apps_list = self.available_apps_cache if self.available_apps_cache else self.fetch_available_apps()
        else:
            apps_list = self.apps_cache if self.apps_cache else self.fetch_remoteapps()
        
        for app in apps_list:
            if app.name.lower() == name.lower():
                return app
        return None
    
    def launch_with_freerdp(self, app_path: str, file_path: str = None) -> bool:
        """Launch app using direct FreeRDP connection"""
        host = self.config.get('server', 'host')
        username = self.config.get('rdp', 'username')
        password = self.config.get('rdp', 'password')
        domain = self.config.get('rdp', 'domain', fallback='')
        port = self.config.get('rdp', 'port', fallback='3389')
        additional_flags = self.config.get('rdp', 'additional_flags', fallback='')
        
        if not username or not password:
            self.log_event("✗ RDP username/password not configured", 'error')
            return False
        
        # Build FreeRDP command
        cmd = [
            'xfreerdp',
            f'/v:{host}:{port}',
            f'/u:{username}',
            f'/p:{password}',
            f'/app:"{app_path}"'
        ]
        
        if domain:
            cmd.append(f'/d:{domain}')
        
        if file_path:
            cmd.append(f'/app-file:"{file_path}"')
        
        # Add additional flags
        if additional_flags:
            cmd.extend(additional_flags.split())
        
        try:
            self.log_event(f"Launching FreeRDP: {app_path}")
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            if result.returncode == 0:
                self.log_event("✓ FreeRDP session completed", 'success')
                return True
            else:
                self.log_event(f"✗ FreeRDP failed: {result.stderr}", 'error')
                return False
        
        except FileNotFoundError:
            self.log_event("✗ FreeRDP not found. Install: sudo apt install freerdp2-x11", 'error')
            return False
        except Exception as e:
            self.log_event
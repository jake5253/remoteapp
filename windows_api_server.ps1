#Requires -RunAsAdministrator

# Enhanced RemoteApp API Server for Windows
# Handles app discovery, launching, installation, process management, power controls, and RemoteApp registry management

param(
    [int]$Port = 8080,
    [string]$AuthToken = $null,
    [switch]$VerboseMode
)

# Registry paths for RemoteApp configuration
$TSAppAllowListPath = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Terminal Server\TSAppAllowList"
$ApplicationsPath = "$TSAppAllowListPath\Applications"

function Write-DebugLog {
    param([string]$Message)
    if ($VerboseMode) {
        $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Write-Host "[$timestamp] $Message"
    }
}

# Generate or load API token
$TokenFile = "$env:APPDATA\RemoteAppServer\api_token.txt"
if (-not $AuthToken) {
    if (Test-Path $TokenFile) {
        $AuthToken = (Get-Content $TokenFile -Raw).Trim()
        Write-DebugLog "Loaded existing API token"
    } else {
        $AuthToken = [System.Guid]::NewGuid().ToString()
        New-Item -Path (Split-Path $TokenFile) -ItemType Directory -Force | Out-Null
        $AuthToken | Set-Content $TokenFile
        Write-DebugLog "Generated new API token: $AuthToken"
    }
} else {
    Write-DebugLog "Using provided API token"
}

function Test-ApiToken {
    param($Request)
    $providedToken = $Request.Headers["Authorization"]
    if ($providedToken) {
        $providedToken = ($providedToken -replace "Bearer ", "").Trim()
    }
    $valid = $providedToken -eq $AuthToken
    Write-DebugLog "Auth token provided: $providedToken. Valid: $valid"
    return $valid
}

function Send-JsonResponse {
    param($Response, $Data, $StatusCode = 200)
    $json = $Data | ConvertTo-Json -Depth 10
    $buffer = [System.Text.Encoding]::UTF8.GetBytes($json)
    $Response.StatusCode = $StatusCode
    $Response.ContentType = "application/json"
    $Response.ContentLength64 = $buffer.Length
    $Response.OutputStream.Write($buffer, 0, $buffer.Length)
    $Response.OutputStream.Close()
    Write-DebugLog "Sent response with status ${StatusCode}: $json"
}

# RemoteApp Registry Functions
function Test-RemoteAppSupport {
    $osInfo = Get-CimInstance -ClassName Win32_OperatingSystem
    $productType = (Get-CimInstance -ClassName Win32_OperatingSystem).ProductType
    
    if ($productType -eq 1) {
        $edition = $osInfo.OperatingSystemSKU
        $supportedSKUs = @(48, 49, 4, 27, 28, 29, 101, 103) # Pro, Enterprise, Education variants
        
        if ($edition -notin $supportedSKUs) {
            Write-DebugLog "This Windows edition may not support RemoteApp functionality."
            return $false
        }
    }
    return $true
}

function Initialize-RemoteAppRegistry {
    Write-DebugLog "Initializing RemoteApp registry structure..."
    
    try {
        if (-not (Test-Path $TSAppAllowListPath)) {
            New-Item -Path $TSAppAllowListPath -Force | Out-Null
        }
        
        if (-not (Test-Path $ApplicationsPath)) {
            New-Item -Path $ApplicationsPath -Force | Out-Null
        }
        
        Set-ItemProperty -Path $TSAppAllowListPath -Name "fDisabledAllowList" -Value 1 -Type DWord -Force
        
        Write-DebugLog "Registry structure initialized successfully."
        return @{ Success = $true; Message = "RemoteApp registry initialized successfully" }
    } catch {
        Write-DebugLog "Failed to initialize registry: $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

function Add-RemoteAppToRegistry {
    param(
        [Parameter(Mandatory=$true)]
        [string]$Name,
        
        [Parameter(Mandatory=$true)]
        [string]$Path,
        
        [int]$CommandLineSetting = 0,
        [string]$RequiredCommandLine = "",
        [string]$IconPath = "",
        [int]$IconIndex = 0,
        [string]$Description = ""
    )
    
    Write-DebugLog "Adding RemoteApp to registry: $Name at $Path"
    
    try {
        # Validate executable path
        if (-not (Test-Path $Path)) {
            return @{ Success = $false; Message = "Executable path '$Path' not found" }
        }
        
        # Create a unique key name for the application
        $AppKeyName = $Name -replace '[^\w\s-]', '' -replace '\s+', '-'
        $AppRegistryPath = "$ApplicationsPath\$AppKeyName"
        
        # Create application registry key
        if (-not (Test-Path $AppRegistryPath)) {
            New-Item -Path $AppRegistryPath -Force | Out-Null
        }
        
        # Set required registry values
        Set-ItemProperty -Path $AppRegistryPath -Name "Name" -Value $Name -Type String -Force
        Set-ItemProperty -Path $AppRegistryPath -Name "Path" -Value $Path -Type String -Force
        Set-ItemProperty -Path $AppRegistryPath -Name "CommandLineSetting" -Value $CommandLineSetting -Type DWord -Force
        
        # Set optional values
        if ($RequiredCommandLine) {
            Set-ItemProperty -Path $AppRegistryPath -Name "RequiredCommandLine" -Value $RequiredCommandLine -Type String -Force
        }
        
        if ($IconPath -and (Test-Path $IconPath)) {
            Set-ItemProperty -Path $AppRegistryPath -Name "IconPath" -Value $IconPath -Type String -Force
            Set-ItemProperty -Path $AppRegistryPath -Name "IconIndex" -Value $IconIndex -Type DWord -Force
        } else {
            Set-ItemProperty -Path $AppRegistryPath -Name "IconPath" -Value $Path -Type String -Force
            Set-ItemProperty -Path $AppRegistryPath -Name "IconIndex" -Value 0 -Type DWord -Force
        }
        
        if ($Description) {
            Set-ItemProperty -Path $AppRegistryPath -Name "Description" -Value $Description -Type String -Force
        }
        
        # Enable the application
        Set-ItemProperty -Path $AppRegistryPath -Name "Disabled" -Value 0 -Type DWord -Force
        
        Write-DebugLog "Successfully added RemoteApp: $Name"
        return @{ Success = $true; Message = "RemoteApp '$Name' added successfully"; RegistryKey = $AppKeyName }
        
    } catch {
        Write-DebugLog "Failed to add RemoteApp '$Name': $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

function Remove-RemoteAppFromRegistry {
    param(
        [Parameter(Mandatory=$true)]
        [string]$Name
    )
    
    Write-DebugLog "Removing RemoteApp from registry: $Name"
    
    try {
        $AppKeyName = $Name -replace '[^\w\s-]', '' -replace '\s+', '-'
        $AppRegistryPath = "$ApplicationsPath\$AppKeyName"
        
        if (Test-Path $AppRegistryPath) {
            Remove-Item -Path $AppRegistryPath -Recurse -Force
            Write-DebugLog "Successfully removed RemoteApp: $Name"
            return @{ Success = $true; Message = "RemoteApp '$Name' removed successfully" }
        } else {
            return @{ Success = $false; Message = "RemoteApp '$Name' not found in registry" }
        }
    } catch {
        Write-DebugLog "Failed to remove RemoteApp '$Name': $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

function Get-RemoteAppsFromRegistry {
    Write-DebugLog "Getting RemoteApps from registry"
    
    try {
        $remoteApps = @()
        
        if (-not (Test-Path $ApplicationsPath)) {
            return @{ Success = $true; RemoteApps = @(); Message = "No RemoteApps found. Registry not initialized." }
        }
        
        $appKeys = Get-ChildItem -Path $ApplicationsPath -ErrorAction SilentlyContinue
        
        foreach ($appKey in $appKeys) {
            $appPath = $appKey.PSPath
            $name = (Get-ItemProperty -Path $appPath -Name "Name" -ErrorAction SilentlyContinue).Name
            $path = (Get-ItemProperty -Path $appPath -Name "Path" -ErrorAction SilentlyContinue).Path
            $disabled = (Get-ItemProperty -Path $appPath -Name "Disabled" -ErrorAction SilentlyContinue).Disabled
            $cmdLineSetting = (Get-ItemProperty -Path $appPath -Name "CommandLineSetting" -ErrorAction SilentlyContinue).CommandLineSetting
            $description = (Get-ItemProperty -Path $appPath -Name "Description" -ErrorAction SilentlyContinue).Description
            $iconPath = (Get-ItemProperty -Path $appPath -Name "IconPath" -ErrorAction SilentlyContinue).IconPath
            $iconIndex = (Get-ItemProperty -Path $appPath -Name "IconIndex" -ErrorAction SilentlyContinue).IconIndex
            
            $status = if ($disabled -eq 1) { "Disabled" } else { "Enabled" }
            $cmdLineDesc = switch ($cmdLineSetting) {
                0 { "No arguments allowed" }
                1 { "Any arguments allowed" }
                2 { "Required arguments only" }
                default { "Unknown" }
            }
            
            $remoteApps += @{
                Name = $name
                Path = $path
                Status = $status
                CommandLineSetting = $cmdLineSetting
                CommandLineDescription = $cmdLineDesc
                Description = $description
                IconPath = $iconPath
                IconIndex = $iconIndex
                RegistryKey = $appKey.Name
            }
        }
        
        Write-DebugLog "Found $($remoteApps.Count) RemoteApps in registry"
        return @{ Success = $true; RemoteApps = $remoteApps }
        
    } catch {
        Write-DebugLog "Failed to get RemoteApps: $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

function Enable-RemoteDesktopConnections {
    Write-DebugLog "Enabling Remote Desktop connections..."
    
    try {
        # Enable Remote Desktop
        Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server" -Name "fDenyTSConnections" -Value 0 -Force
        
        # Enable Network Level Authentication
        Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp" -Name "UserAuthentication" -Value 1 -Force
        
        # Configure Windows Firewall
        Enable-NetFirewallRule -DisplayGroup "Remote Desktop" -ErrorAction Stop
        
        Write-DebugLog "Remote Desktop enabled successfully"
        return @{ Success = $true; Message = "Remote Desktop enabled successfully" }
    } catch {
        Write-DebugLog "Failed to enable Remote Desktop: $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

# Get list of installed applications
function Get-InstalledApps {
    $apps = @()
    
    # Get from registry - both 32 and 64 bit
    $registryPaths = @(
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    
    foreach ($path in $registryPaths) {
        Get-ItemProperty $path -ErrorAction SilentlyContinue | 
        Where-Object { $_.DisplayName -and $_.InstallLocation } |
        ForEach-Object {
            $appPath = $null
            if ($_.InstallLocation) {
                # Look for common executable names
                $commonExes = @('*.exe') 
                $exeFiles = Get-ChildItem -Path $_.InstallLocation -Include $commonExes -Recurse -ErrorAction SilentlyContinue | 
                           Where-Object { $_.Name -notmatch '(uninstall|setup|install)' } |
                           Select-Object -First 1
                if ($exeFiles) {
                    $appPath = $exeFiles.FullName
                }
            }
            
            if ($appPath) {
                $apps += @{
                    Name = $_.DisplayName
                    Path = $appPath
                    Version = $_.DisplayVersion
                    Publisher = $_.Publisher
                    InstallLocation = $_.InstallLocation
                }
            }
        }
    }
    
    # Add some common Windows apps
    $commonApps = @(
        @{ Name = "Notepad"; Path = "notepad.exe" },
        @{ Name = "Calculator"; Path = "calc.exe" },
        @{ Name = "Paint"; Path = "mspaint.exe" },
        @{ Name = "WordPad"; Path = "write.exe" }
    )
    
    $apps += $commonApps
    return $apps | Sort-Object Name
}

# Generate RDP file for RemoteApp connection
function New-RemoteAppRdpFile {
    param(
        [Parameter(Mandatory=$true)]
        [string]$RemoteAppName,
        [Parameter(Mandatory=$true)]
        [string]$ServerAddress,
        [string]$OutputPath = $null,
        [string]$Username = $null,
        [int]$Port = 3389
    )
    
    try {
        if (-not $OutputPath) {
            $OutputPath = "$env:TEMP\$RemoteAppName.rdp"
        }
        
        $rdpContent = @"
screen mode id:i:2
use multimon:i:0
desktopwidth:i:1024
desktopheight:i:768
session bpp:i:32
winposstr:s:0,3,0,0,800,600
compression:i:1
keyboardhook:i:2
audiocapturemode:i:0
videoplaybackmode:i:1
connection type:i:7
networkautodetect:i:1
bandwidthautodetect:i:1
displayconnectionbar:i:1
enableworkspacereconnect:i:0
disable wallpaper:i:0
allow font smoothing:i:0
allow desktop composition:i:0
disable full window drag:i:1
disable menu anims:i:1
disable themes:i:0
disable cursor setting:i:0
bitmapcachepersistenable:i:1
full address:s:$ServerAddress`:$Port
audiomode:i:0
redirectprinters:i:1
redirectcomports:i:0
redirectsmartcards:i:1
redirectclipboard:i:1
redirectposdevices:i:0
autoreconnection enabled:i:1
authentication level:i:2
prompt for credentials:i:0
negotiate security layer:i:1
remoteapplicationmode:i:1
remoteapplicationname:s:$RemoteAppName
remoteapplicationprogram:s:$RemoteAppName
alternate shell:s:rdpinit.exe
remoteapplicationcmdline:s:
"@

        if ($Username) {
            $rdpContent += "`nusername:s:$Username"
        }

        $rdpContent | Set-Content -Path $OutputPath -Encoding UTF8
        
        Write-DebugLog "Generated RDP file for RemoteApp '$RemoteAppName' at '$OutputPath'"
        return @{ Success = $true; Message = "RDP file generated successfully"; RdpFilePath = $OutputPath }
        
    } catch {
        Write-DebugLog "Failed to generate RDP file: $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

# Convert Linux path to RDP tsclient path
function ConvertTo-RdpPath {
    param([string]$LinuxPath)
    if ($LinuxPath.StartsWith('/')) {
        $rdpPath = $LinuxPath.Substring(1).Replace('/', '\')
        return "\\tsclient\$rdpPath"
    }
    return $LinuxPath
}

# Clean up temporary RemoteApp installers
function Remove-TemporaryRemoteApp {
    param(
        [Parameter(Mandatory=$true)]
        [string]$TemporaryRemoteAppName
    )
    
    try {
        Write-DebugLog "Cleaning up temporary RemoteApp: $TemporaryRemoteAppName"
        $result = Remove-RemoteAppFromRegistry -Name $TemporaryRemoteAppName
        return $result
    } catch {
        Write-DebugLog "Failed to clean up temporary RemoteApp: $($_.Exception.Message)"
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

# Kill process by name or ID
function Stop-AppProcess {
    param(
        [string]$ProcessName = $null,
        [int]$ProcessId = 0
    )
    
    try {
        if ($ProcessId -gt 0) {
            Stop-Process -Id $ProcessId -Force
            return @{ Success = $true; Message = "Process $ProcessId terminated" }
        } elseif ($ProcessName) {
            $processes = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue
            if ($processes) {
                $processes | Stop-Process -Force
                return @{ Success = $true; Message = "Processes with name '$ProcessName' terminated" }
            } else {
                return @{ Success = $false; Message = "No processes found with name '$ProcessName'" }
            }
        }
        return @{ Success = $false; Message = "Either ProcessName or ProcessId must be provided" }
    } catch {
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

# Put system to sleep
function Set-SystemSleep {
    try {
        Add-Type -TypeDefinition @"
            using System;
            using System.Runtime.InteropServices;
            public class PowerManagement {
                [DllImport("powrprof.dll", SetLastError = true)]
                public static extern bool SetSuspendState(bool hibernate, bool forceCritical, bool disableWakeEvent);
            }
"@
        [PowerManagement]::SetSuspendState($false, $false, $false)
        return @{ Success = $true; Message = "System going to sleep" }
    } catch {
        return @{ Success = $false; Message = $_.Exception.Message }
    }
}

# Check if running as administrator
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Error "This script must be run as Administrator for full functionality."
    exit 1
}

# Check RemoteApp support
if (-not (Test-RemoteAppSupport)) {
    Write-Warning "RemoteApp functionality may not be available on this Windows edition."
}

# Initialize RemoteApp registry at startup
Write-Host "Initializing RemoteApp registry..." -ForegroundColor Yellow
$initResult = Initialize-RemoteAppRegistry
if ($initResult.Success) {
    Write-Host "RemoteApp registry initialized successfully" -ForegroundColor Green
} else {
    Write-Warning "Failed to initialize RemoteApp registry: $($initResult.Message)"
}

# Enable Remote Desktop at startup
Write-Host "Enabling Remote Desktop connections..." -ForegroundColor Yellow
$rdpResult = Enable-RemoteDesktopConnections
if ($rdpResult.Success) {
    Write-Host "Remote Desktop enabled successfully" -ForegroundColor Green
} else {
    Write-Warning "Failed to enable Remote Desktop: $($rdpResult.Message)"
}

# Start HTTP listener
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://+:$Port/")

try {
    $listener.Start()
    Write-Host "Enhanced RemoteApp API Server started on port $Port"
    Write-DebugLog "API Token: $AuthToken"
    Write-Host "Use Ctrl+C to stop the server"

    while ($listener.IsListening) {
        Write-DebugLog "Waiting for incoming request..."
        $context = $listener.GetContext()
        $request = $context.Request
        $response = $context.Response

        $ip = $request.RemoteEndPoint.Address.ToString()
        Write-DebugLog "Incoming request from IP: $ip"
        Write-DebugLog "Request: $($request.HttpMethod) $($request.Url.AbsolutePath)"

        # Add CORS headers
        $response.Headers.Add("Access-Control-Allow-Origin", "*")
        $response.Headers.Add("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        $response.Headers.Add("Access-Control-Allow-Headers", "Content-Type, Authorization")

        # Handle preflight requests
        if ($request.HttpMethod -eq "OPTIONS") {
            Write-DebugLog "Preflight OPTIONS request from $ip"
            $response.StatusCode = 200
            $response.Close()
            continue
        }

        # Check authentication (skip for status endpoint)
        if ($request.Url.AbsolutePath -ne "/api/status" -and -not (Test-ApiToken $request)) {
            Write-DebugLog "Unauthorized request from $ip to $($request.Url.AbsolutePath)"
            Send-JsonResponse $response @{ Error = "Unauthorized" } 401
            continue
        }

        try {
            switch ($request.HttpMethod) {
                "GET" {
                    Write-DebugLog "Processing GET request for $($request.Url.AbsolutePath)"
                    switch ($request.Url.AbsolutePath) {
                        "/api/installed" {
                            $apps = Get-InstalledApps
                            Write-DebugLog "Retrieved list of available apps for RemoteApp: $($apps.Count) entries"
                            Send-JsonResponse $response @{ AvailableApps = $apps }
                        }
                        "/api/remoteapps" {
                            $result = Get-RemoteAppsFromRegistry
                            Write-DebugLog "Retrieved RemoteApps from registry: $($result.RemoteApps.Count) entries"
                            Send-JsonResponse $response $result
                        }
                        "/api/status" {
                            Write-DebugLog "Responding to status check"
                            $remoteAppSupport = Test-RemoteAppSupport
                            Send-JsonResponse $response @{ 
                                Status = "Online"
                                Timestamp = Get-Date -Format "o"
                                RemoteAppSupport = $remoteAppSupport
                                IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
                            }
                        }
                        default {
                            Write-DebugLog "GET request to unknown path: $($request.Url.AbsolutePath)"
                            Send-JsonResponse $response @{ Error = "Not Found" } 404
                        }
                    }
                }
                "POST" {
                    Write-DebugLog "Processing POST request for $($request.Url.AbsolutePath)"
                    # Read request body
                    $reader = New-Object System.IO.StreamReader($request.InputStream)
                    $body = $reader.ReadToEnd()
                    $reader.Close()
                    Write-DebugLog "Request body: $body"
                    $data = $null
                    try {
                        $data = $body | ConvertFrom-Json
                    } catch {
                        Write-DebugLog "Failed to parse JSON body: $_"
                        Send-JsonResponse $response @{ Error = "Invalid JSON" } 400
                        continue
                    }
                    
                    switch ($request.Url.AbsolutePath) {
                        "/api/remoteapps/rdp" {
                            if (-not $data.RemoteAppName -or -not $data.ServerAddress) {
                                Write-DebugLog "RDP file generation request missing RemoteAppName or ServerAddress"
                                Send-JsonResponse $response @{ Error = "RemoteAppName and ServerAddress are required" } 400
                                continue
                            }
                            Write-DebugLog "Generating RDP file for: $($data.RemoteAppName) on server: $($data.ServerAddress)"
                            
                            # Prepare parameters with proper null handling
                            $rdpParams = @{
                                RemoteAppName = $data.RemoteAppName
                                ServerAddress = $data.ServerAddress
                                OutputPath = if ($data.OutputPath) { $data.OutputPath } else { $null }
                                Username = if ($data.Username) { $data.Username } else { $null }
                                Port = if ($null -ne $data.Port) { $data.Port } else { 3389 }
                            }
                            
                            $result = New-RemoteAppRdpFile @rdpParams
                            Write-DebugLog "RDP file generation result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        "/api/remoteapps/cleanup" {
                            if (-not $data.TemporaryRemoteAppName) {
                                Write-DebugLog "Cleanup request missing TemporaryRemoteAppName"
                                Send-JsonResponse $response @{ Error = "TemporaryRemoteAppName is required" } 400
                                continue
                            }
                            Write-DebugLog "Cleaning up temporary RemoteApp: $($data.TemporaryRemoteAppName)"
                            $result = Remove-TemporaryRemoteApp -TemporaryRemoteAppName $data.TemporaryRemoteAppName
                            Write-DebugLog "Cleanup result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        "/api/install" {
                            if (-not $data.InstallerPath) {
                                Write-DebugLog "Install request missing InstallerPath"
                                Send-JsonResponse $response @{ Error = "InstallerPath is required" } 400
                                continue
                            }
                            Write-DebugLog "Creating temporary RemoteApp for installer: $($data.InstallerPath)"
                            $result = New-TemporaryInstallerRemoteApp -InstallerPath $data.InstallerPath
                            Write-DebugLog "Temporary installer RemoteApp result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        "/api/kill" {
                            Write-DebugLog "Kill request for ProcessName: $($data.ProcessName), ProcessId: $($data.ProcessId)"
                            $result = Stop-AppProcess -ProcessName $data.ProcessName -ProcessId $data.ProcessId
                            Write-DebugLog "Kill result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        "/api/power/sleep" {
                            Write-DebugLog "Power sleep request received"
                            $result = Set-SystemSleep
                            Write-DebugLog "Power sleep result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        "/api/remoteapps/add" {
                            if (-not $data.Name -or -not $data.Path) {
                                Write-DebugLog "RemoteApp add request missing Name or Path"
                                Send-JsonResponse $response @{ Error = "Name and Path are required" } 400
                                continue
                            }
                            Write-DebugLog "Adding RemoteApp: $($data.Name) at $($data.Path)"
                            
                            # Prepare parameters with proper null coalescing
                            $params = @{
                                Name = $data.Name
                                Path = $data.Path
                                CommandLineSetting = if ($null -ne $data.CommandLineSetting) { $data.CommandLineSetting } else { 0 }
                                RequiredCommandLine = if ($data.RequiredCommandLine) { $data.RequiredCommandLine } else { "" }
                                IconPath = if ($data.IconPath) { $data.IconPath } else { "" }
                                IconIndex = if ($null -ne $data.IconIndex) { $data.IconIndex } else { 0 }
                                Description = if ($data.Description) { $data.Description } else { "" }
                            }
                            
                            $result = Add-RemoteAppToRegistry @params
                            Write-DebugLog "RemoteApp add result: $($result | ConvertTo-Json)"
                            Send-JsonResponse $response $result
                        }
                        default {
                            Write-DebugLog "POST request to unknown path: $($request.Url.AbsolutePath)"
                            Send-JsonResponse $response @{ Error = "Not Found" } 404
                        }
                    }
                }
                "DELETE" {
                    Write-DebugLog "Processing DELETE request for $($request.Url.AbsolutePath)"
                    
                    switch ($request.Url.AbsolutePath) {
                        "/api/remoteapps/remove" {
                            # Read request body for DELETE
                            $reader = New-Object System.IO.StreamReader($request.InputStream)
                            $body = $reader.ReadToEnd()
                            $reader.Close()
                            Write-DebugLog "Delete request body: $body"
                            
                            try {
                                $data = $body | ConvertFrom-Json
                                if (-not $data.Name) {
                                    Write-DebugLog "RemoteApp remove request missing Name"
                                    Send-JsonResponse $response @{ Error = "Name is required" } 400
                                    continue
                                }
                                Write-DebugLog "Removing RemoteApp: $($data.Name)"
                                $result = Remove-RemoteAppFromRegistry -Name $data.Name
                                Write-DebugLog "RemoteApp remove result: $($result | ConvertTo-Json)"
                                Send-JsonResponse $response $result
                            } catch {
                                Write-DebugLog "Failed to parse JSON body: $_"
                                Send-JsonResponse $response @{ Error = "Invalid JSON" } 400
                            }
                        }
                        default {
                            Write-DebugLog "DELETE request to unknown path: $($request.Url.AbsolutePath)"
                            Send-JsonResponse $response @{ Error = "Not Found" } 404
                        }
                    }
                }
                default {
                    Write-DebugLog "Unsupported HTTP method: $($request.HttpMethod)"
                    Send-JsonResponse $response @{ Error = "Method Not Allowed" } 405
                }
            }
        } catch {
            Write-DebugLog "Error processing request: $($_.Exception.Message)"
            Send-JsonResponse $response @{ Error = "Internal Server Error"; Details = $_.Exception.Message } 500
        }
    }
} catch {
    Write-Host "Failed to start server: $($_.Exception.Message)"
} finally {
    if ($listener.IsListening) {
        $listener.Stop()
    }
    Write-Host "Server stopped"
}
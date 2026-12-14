# Spec Delta

## Purpose

Lets a user turn a freshly flashed Armbian board into a working recorder with one command over SSH, and upgrade it later the same way.

## ADDED Requirements

### Requirement: One-command install
The project SHALL provide an install script, published in its public GitHub repository, that installs the recorder when run as `curl -fsSL <script-url> | sudo bash` on the board.

#### Scenario: Fresh board
- **WHEN** the user runs the install command over SSH on a freshly flashed Armbian board with internet access
- **THEN** the script installs all dependencies and the application without further input and exits with status 0

### Requirement: Install application, config and log directory
The script SHALL install the application under `/opt/live-rec-pi`, create the local log directory, and write a default config to `/etc/live-rec-pi/config.toml` only if no config exists there.

#### Scenario: No existing config
- **WHEN** the script runs and `/etc/live-rec-pi/config.toml` does not exist
- **THEN** a config file with every default value is created

#### Scenario: Existing config
- **WHEN** the script runs and `/etc/live-rec-pi/config.toml` already exists
- **THEN** the file is left unchanged

### Requirement: Register a boot service
The script SHALL register the recorder as a systemd service that is enabled at boot, and SHALL start it immediately.

#### Scenario: After install
- **WHEN** the script finishes successfully
- **THEN** the service is running and enabled

#### Scenario: After reboot
- **WHEN** the board is rebooted after installation
- **THEN** the service starts without user action

### Requirement: Re-running upgrades in place
Running the script again SHALL replace the application with the requested version while keeping the config and all logs, and SHALL restart the service.

#### Scenario: Upgrade
- **WHEN** the script is run on a board that already has the recorder installed
- **THEN** the new version is running, and the config file and local logs are unchanged

### Requirement: Selectable version
The script SHALL install the latest published release by default, and SHALL install a specific release when the user names one.

#### Scenario: Pinned version
- **WHEN** the user runs the install command with version `v0.2.0` requested
- **THEN** release `v0.2.0` is installed

### Requirement: Fail safely
Before changing anything, the script SHALL check that it runs as root, on a systemd-based Debian/Armbian system with Python 3.11 or newer, and with network access to GitHub. On any failed check or step it SHALL print the reason, exit non-zero, and SHALL NOT leave a new service enabled that points at an incomplete install.

#### Scenario: Not root
- **WHEN** the script is run without `sudo`
- **THEN** it prints that root is required, changes nothing, and exits non-zero

#### Scenario: Download fails mid-install
- **WHEN** the application download fails on a board with no previous install
- **THEN** the script exits non-zero and no recorder service is enabled

### Requirement: Download only over HTTPS
The script SHALL fetch every file over HTTPS only.

#### Scenario: Script sources
- **WHEN** the script downloads the application
- **THEN** every download URL it uses starts with `https://`

### Requirement: Install summary
On success the script SHALL print the installed version, the service status and the config file path.

#### Scenario: Summary shown
- **WHEN** the install completes
- **THEN** the output shows the version, that the service is active, and `/etc/live-rec-pi/config.toml`

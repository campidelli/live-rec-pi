# Spec Delta

## Purpose

Chooses a USB-attached drive that is safe and fit for recording audio, and guarantees audio never goes to the board's SD card or eMMC.

## ADDED Requirements

### Requirement: Use only USB-attached storage for audio
The system SHALL write audio only to block devices attached over USB. SD card and eMMC devices SHALL never be selected, whatever their mount point.

#### Scenario: Only the boot SD card is present
- **WHEN** no USB drive is connected
- **THEN** the system does not start a session and logs that no USB drive was found

#### Scenario: USB drive connected
- **WHEN** a USB pen drive or external disk is connected
- **THEN** the system considers it as a recording target

### Requirement: Drive must be mounted and writable
The system SHALL make a USB drive available for writing (mounting it if needed) and SHALL verify it is writable before selecting it.

#### Scenario: Drive mounted read-only
- **WHEN** a connected USB drive can only be mounted read-only
- **THEN** the system does not select it and logs that the drive is not writable

#### Scenario: Drive re-plugged after an unclean removal
- **WHEN** a drive that was pulled mid-session is plugged back in
- **THEN** the system releases any stale mount of that drive, mounts it again and verifies it is writable before selecting it

### Requirement: Drive must have enough free space
The system SHALL select a drive only if its free space is at or above a configurable minimum.

#### Scenario: Drive below the free-space minimum
- **WHEN** the only connected USB drive has less free space than the minimum
- **THEN** the system does not start a session, logs that the drive is full, and keeps waiting

### Requirement: Choose one drive when several are connected
When more than one USB drive qualifies, the system SHALL select the first qualifying drive in a stable order and log which one it chose.

#### Scenario: Two qualifying drives
- **WHEN** two writable USB drives with enough free space are connected
- **THEN** the system records to exactly one of them and logs its device and mount point

### Requirement: Detect drive loss
While recording, the system SHALL treat a removed drive and a drive that runs out of space the same way: as drive loss.

#### Scenario: Drive pulled during recording
- **WHEN** the USB drive is removed during a session
- **THEN** the system recognises drive loss and ends the session as described in `recording-session`

#### Scenario: Drive fills up during recording
- **WHEN** a write fails because the drive is full
- **THEN** the system logs that the drive is full and treats it as drive loss

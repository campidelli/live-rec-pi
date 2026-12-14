# Spec Delta

## Purpose

Keeps a durable record of each recording session and of what the recorder did between sessions, both on the USB drive and on the board itself, so failures can be diagnosed even when the drive is lost.

## ADDED Requirements

### Requirement: Session log on the drive
Each session folder SHALL contain a `rec.log` file recording at least: session start, selected mixer and drive, sample rate and channel count, clock time at start, dropped-audio events, and the reason the session ended.

#### Scenario: Normal session
- **WHEN** a session starts and later ends because the mixer was unplugged
- **THEN** `rec.log` in the session folder contains the start details and the end reason

### Requirement: Session log mirror on the board
For each session, the system SHALL write the same log lines to `rec_YYYYMMDDHHMMSS.log` in a configurable local directory on the board (default `/var/lib/live-rec-pi/logs/`), using the session folder's exact name. The directory SHALL be on persistent storage, not RAM-backed.

#### Scenario: Drive pulled mid-session
- **WHEN** the drive is removed during session `rec_20261214143800`
- **THEN** `/var/lib/live-rec-pi/logs/rec_20261214143800.log` contains the session's log lines including the drive-loss reason

#### Scenario: Folder name was bumped
- **WHEN** the session folder became `rec_20261214143802` because earlier names were taken
- **THEN** the local log is named `rec_20261214143802.log`

### Requirement: Waiting log on the board
The system SHALL log events that happen outside a session (no mixer, unsupported device, no drive, drive not writable, drive full) to `waiting.log` in the local log directory. The file SHALL be kept under a configurable size limit.

#### Scenario: Drive never detected
- **WHEN** the board runs for an hour with the mixer connected but no drive
- **THEN** `waiting.log` shows the system waiting for a drive

#### Scenario: Size limit reached
- **WHEN** `waiting.log` reaches its size limit
- **THEN** the oldest content is discarded so the file stays under the limit

### Requirement: Logs are durable at each flush
Log files SHALL be made durable at the same flush interval as audio, and immediately when a session ends.

#### Scenario: Power cut
- **WHEN** power is lost
- **THEN** both session logs contain every line written up to at most one flush interval before the cut

### Requirement: Local session log retention
The system SHALL keep only the newest N session logs in the local log directory, N configurable (default 100), deleting older ones.

#### Scenario: Limit exceeded
- **WHEN** a new session starts and 100 local session logs already exist
- **THEN** the oldest local session log is deleted

### Requirement: Never write audio to the board
Only log files SHALL be written to the board's SD card or eMMC by the recorder.

#### Scenario: Local directory contents
- **WHEN** the local log directory is inspected after any number of sessions
- **THEN** it contains only log files

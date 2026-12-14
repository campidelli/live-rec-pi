# Spec Delta

## Purpose

Defines a recording session: when it starts, where and how per-channel audio is written, how it survives power loss, and how it ends and restarts.

## ADDED Requirements

### Requirement: Start automatically at boot
The system SHALL start at boot without user interaction and SHALL begin a session as soon as a supported mixer and a qualifying USB drive are both available.

#### Scenario: Both present at boot
- **WHEN** the board boots with the XR18 and a qualifying USB drive connected
- **THEN** a session starts without any user action

#### Scenario: One is missing
- **WHEN** either the mixer or a qualifying drive is missing
- **THEN** no session starts and the system keeps waiting

### Requirement: Session folder naming
Each session SHALL be written to a new folder at the root of the selected drive named `rec_YYYYMMDDHHMMSS` from the system clock at session start. If that name exists, the system SHALL add one second until the name is free.

#### Scenario: Name is free
- **WHEN** a session starts at 2026-12-14 14:38:00 and no folder of that name exists
- **THEN** the folder `rec_20261214143800` is created

#### Scenario: Name already taken
- **WHEN** `rec_20261214143800` and `rec_20261214143801` already exist
- **THEN** the session uses `rec_20261214143802`

### Requirement: One WAV file per channel
The system SHALL record every channel the mixer sends over USB, each to its own WAV file named `<NN>-channel.wav`, where `NN` is the 1-based channel number padded to two digits. Files SHALL use the sample rate chosen in `device-detection`, at 24-bit resolution when capture is 32-bit or 24-bit and 16-bit when capture is 16-bit.

#### Scenario: XR18 session files
- **WHEN** a session records from the XR18
- **THEN** the folder contains `01-channel.wav` through `18-channel.wav`, one channel each

### Requirement: Periodic durable flush
At a configurable flush interval (default 10 s), the system SHALL make all audio captured so far durable on the drive, with each WAV header stating the length of the audio written up to that point.

#### Scenario: Power cut mid-session
- **WHEN** power is lost during a session
- **THEN** after reboot every WAV file of that session opens in a standard audio player and contains audio up to at most one flush interval before the cut

### Requirement: No audio dropped by slow drive writes
Capture SHALL continue without loss while the drive is briefly slow to accept writes, up to a configurable buffer length (default 10 s of audio). Any dropped audio SHALL be logged with its time and length.

#### Scenario: Drive stalls during flush
- **WHEN** the drive stops accepting writes for a time shorter than the buffer length
- **THEN** no audio is lost

#### Scenario: Buffer overrun
- **WHEN** audio is lost because the buffer filled or capture fell behind
- **THEN** the session log records when it happened and how much was lost

### Requirement: End session on device or drive loss
A session SHALL end when the mixer is removed or on drive loss. After ending, the system SHALL return to waiting and start a new session, in a new folder, when both are available again.

#### Scenario: Mixer removed
- **WHEN** the mixer is unplugged during a session
- **THEN** the system finalises the WAV headers, logs the reason, makes everything durable, and returns to waiting

#### Scenario: Drive removed
- **WHEN** the drive is pulled during a session
- **THEN** the system logs the reason to the logs it can still reach, releases the drive, and returns to waiting

#### Scenario: Devices return
- **WHEN** the removed mixer or drive is connected again and both qualify
- **THEN** a new session starts in a new folder

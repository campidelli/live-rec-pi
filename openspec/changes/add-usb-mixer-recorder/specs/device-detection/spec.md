# Spec Delta

## Purpose

Finds a USB audio interface connected to the board and decides whether it is a supported mixer the recorder can capture from.

## ADDED Requirements

### Requirement: Detect connected USB audio interfaces
While waiting, the system SHALL check for connected USB audio interfaces at a configurable poll interval (default 2 s).

#### Scenario: Mixer plugged in after boot
- **WHEN** no audio interface is connected at boot and the XR18 is plugged in later
- **THEN** the system detects it within one poll interval

#### Scenario: Nothing connected
- **WHEN** no USB audio interface is connected
- **THEN** the system keeps waiting and logs that no audio device was found

### Requirement: Accept only supported devices
The system SHALL treat a USB audio interface as supported only if its USB vendor and product ID match an entry in a configurable list of supported devices. The default list SHALL contain the Behringer XR18.

#### Scenario: XR18 connected
- **WHEN** the connected audio interface's USB IDs match the XR18 entry
- **THEN** the system marks the mixer as ready

#### Scenario: Unsupported interface connected
- **WHEN** a USB audio interface is connected whose IDs are not in the supported list
- **THEN** the system does not record from it, logs its name and USB IDs as unsupported, and keeps waiting

### Requirement: Detect mixer removal
While recording, the system SHALL detect that the mixer has been disconnected.

#### Scenario: Mixer unplugged during recording
- **WHEN** the mixer's USB cable is pulled during a session
- **THEN** the system recognises the device as gone and ends the session as described in `recording-session`

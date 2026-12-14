# Spec Delta

## Purpose

Finds a USB audio interface connected to the board, decides whether it is a supported mixer, and works out how to capture from it.

## ADDED Requirements

### Requirement: Detect connected capture devices
While waiting, the system SHALL check the audio capture devices the OS exposes at a configurable poll interval (default 2 s).

#### Scenario: Mixer plugged in after boot
- **WHEN** no audio interface is connected at boot and the XR18 is plugged in later
- **THEN** the system detects it within one poll interval

#### Scenario: Nothing connected
- **WHEN** no audio capture device is present
- **THEN** the system keeps waiting and logs that no audio device was found

### Requirement: Identify a supported mixer by name
A capture device SHALL count as a supported mixer when its card ID, card name or device name contains, ignoring case, any name pattern of an entry in a configurable list of supported devices. The default list SHALL hold one entry, the XR18, with patterns `XR18`, `X18`, `XAIR` and `X AIR`. If several devices match, the first one SHALL be used.

#### Scenario: XR18 connected
- **WHEN** a capture device whose card name contains `XR18` is present
- **THEN** the system identifies it as the XR18

#### Scenario: Name matched regardless of case
- **WHEN** a capture device's card ID is `X18XR18` or its name contains `x air`
- **THEN** the system identifies it as the XR18

#### Scenario: Unsupported interface connected
- **WHEN** a capture device is present whose names match no pattern
- **THEN** the system does not record from it, logs its card ID and name as unsupported, and keeps waiting

#### Scenario: Other device from the same brand
- **WHEN** a Behringer interface that is not an XR18 is connected and its names contain `BEHRINGER` but no XR18 pattern
- **THEN** the system does not treat it as a supported mixer

### Requirement: Read capture parameters before recording
Before a session starts, the system SHALL determine the matched mixer's capture channel count, sample rate and sample format. It SHALL use 48 kHz when the device offers it and otherwise the first rate offered, and SHALL pick the first available format in the order 32-bit, packed 24-bit, 16-bit.

#### Scenario: XR18 parameters
- **WHEN** the XR18 is identified and offers 18 capture channels at 44.1 and 48 kHz in 32-bit format
- **THEN** the session is set up for 18 channels, 48 kHz, 32-bit capture, and these values are logged

#### Scenario: Parameters readable while the device is busy
- **WHEN** another process already holds the mixer's capture device open
- **THEN** the system still determines the channel count, or logs why it could not

#### Scenario: Parameters cannot be determined
- **WHEN** the channel count cannot be read, or the device offers none of the supported formats
- **THEN** the system does not start a session, logs the reason and the formats the device offers, and keeps waiting

### Requirement: Detect mixer removal
While recording, the system SHALL detect that the mixer has been disconnected.

#### Scenario: Mixer unplugged during recording
- **WHEN** the mixer's USB cable is pulled during a session
- **THEN** the system recognises the device as gone and ends the session as described in `recording-session`

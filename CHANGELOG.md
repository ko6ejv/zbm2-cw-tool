## ZBM2 CW Tool 3.9.1

- **New radio: (tr)uSDX + DigiRig Lite** (the Lite with PTT). Pick it in the Setup Wizard. Sound and push-to-talk go through the Lite; its red PTT light shows it keying. The Lite has no COM port, so the old (tr)uSDX choice could not key it. Plug in the radio's own USB-C as well and the app reads and sets the frequency; without it you can still send.
- **uConsole / Linux:** Linux blocks the Lite's PTT until it is allowed once. The wizard tells you if that is the case and shows the one command to run. New installs do it for you.
- **(tr)uSDX rig control fixed.** It used to freeze a few seconds after the app started, because the radio answers "?;" to requests it doesn't know. The app now talks to it as a Kenwood TS-480 at 38400 baud and skips those requests. Already set up for a (tr)uSDX? Run the Setup Wizard and pick your radio again.

## ZBM2 CW Tool 3.9.0

- **Runs on a Mac (beta: not yet tried with a real radio on a Mac, please tell us how yours goes).** Download the .dmg for your Mac (Apple Silicon or Intel, macOS 14 or newer), drag the app to Applications, done: Python, the neural decoder and Hamlib (rig control) are all inside. Same screens, same Setup Wizard. The first time, macOS asks to confirm an app from outside the App Store and to allow the microphone (that is how it hears your radio): see **Install > Mac (beta)** in the README.
- **Mac keys:** Cmd+1 ... Cmd+8 = F1 ... F8 (no fn key needed), Cmd+L logs, Cmd+N starts the next contact, Cmd+S saves Rig Setup. Cmd+Q stops transmitting before it closes.
- **CONTEST tab fixed** for anyone who hasn't filled in a name: it came up blank before.

## ZBM2 CW Tool 3.8.1

- **RTL-SDR is now a radio choice.** In the Setup Wizard pick **RTL-SDR (receive only)** as your radio (or the new "RTL-SDR receiver" connection type). Type a start frequency and gain, and the uConsole AIO SDR (or any RTL dongle) becomes the receiver: copy, explain and log CW with no radio attached. It never transmits; answer with your own radio and key. Tune with the BAND list or the frequency box. Pick a real radio again and it goes back to radio audio by itself.

## ZBM2 CW Tool 3.8.0

- **Screen colours:** AMBER, GREEN, CYAN, BLUE, PURPLE, ORANGE-RED or WHITE (high contrast). Pick one on the first page of the Setup Wizard or in Rig Setup > Station. One click repaints the whole app, logo included, and it's remembered.
- **Mic mode (no cable):** no radio connected? Put the radio next to the PC and the app listens through the computer's microphone, types out both sides and logs the contact. You send with your own key or paddle. Pick it in the Setup Wizard; if no radio is found the app offers it once, and never again.
- **Expert mode hears your own sending:** everything from "DE yourcall" to your K / KN / BK shows in red as your over and is never mistaken for their report.
- **Every sound also shows on screen** as a big word (K YOUR TURN, TU LOGGED...), even with sounds off. The bottom bar turns red and says ON AIR while you transmit.
- **uConsole / laptops:** arrow keys / D-pad: left-right tunes 100 Hz (Shift = 1 kHz), up-down steps through the stations on frequency. uConsole A/B/X/Y = send / STOP / log / next tab. Battery gauge, and a battery saver that turns on below 30% when unplugged. GPS (gpsd or the uConsole AIO board) keeps your grid square up to date. Fits 1280x720 screens properly.
- **RTL-SDR as the receiver** (Rig Setup > Audio > Receive from): decode CW with no radio audio at all, HF included.

## ZBM2 CW Tool 3.7.7

- **CHAT keeps your partner when their call is half-copied.** A call missing a letter or with one letter misread (J6BXN, KJ6BKN for KJ6BXN) is now treated as the station you're already talking to, instead of a "new station" that took over the chat, the profile and the worked-before mark.

## ZBM2 CW Tool 3.7.6

- **CLEAR CHAT** button in CHAT (under LOG THIS CHAT): empties the chat window and buddy list for a fresh room. Your saved chat logs are kept.
- Changing band starts a fresh chat room by itself ("Band changed to 20M - new room"). Tuning within a band doesn't.

## ZBM2 CW Tool 3.7.5

- **Rig Setup SAVE / CANCEL fixed:** they sit on a bar at the bottom of the window and are always on screen (before, long tabs pushed them off the bottom). Bigger buttons, Ctrl+S saves, Esc cancels. Long tabs scroll with the mouse wheel, and the window and its text grow on big screens.
- **SPOTS:** click any column heading to sort (click again to reverse). New **Find** box: W6 = calls starting W6, 6 = call area 6, JAPAN = a country, K*6* = a pattern. New Country column. The list is dark like the rest of the app.
- **Country in THEM:** their country (with continent and CQ zone) shows under their callsign, worked out from the callsign with no internet needed. Portable calls count where they are (DL/W1AW = Germany). The country is saved in your log too.
- **Band conditions:** DAY and NITE headings over the dots; hover a dot for "80m-40m at NIGHT: Fair". If hamqsl.com can't be reached it shows BANDS ? in red with the reason, and it now tries other ways to connect.

## ZBM2 CW Tool 3.7.4

- **CHAT room shows the other station.** Their overs used to vanish when static followed their K. Now each over shows as soon as they send K / KN / BK / SK, when you start sending, or after they pause 3 seconds. Pure static is left out.
- **Picking a speed sticks.** Setting the fixed WPM box (arrows or typing) now sends at that speed and turns "Match their speed" off; tick it again to follow the other station.

## ZBM2 CW Tool 3.7.3

- **World Radio League logbook:** paste your WRL API key in Rig Setup > Online (WRL: Integrations > Developer API > Generate API key), press **Test WRL key**, and tick **Auto-upload to World Radio League**. Every contact you LOG goes straight into your WRL logbook (call, time, frequency, band, CW, both reports, name, QTH, grids, power, POTA parks). Contacts already there are recognised, not doubled.
- GridTracker now shows what you're sending while you transmit.

## ZBM2 CW Tool 3.7.2

- **2 m in the BAND list.** It lands on 144.050 MHz (the CW calling frequency, above the EME/weak-signal stretch); CLEAR FREQ looks for an open spot between 144.020 and 144.100. All license classes can use it.

## ZBM2 CW Tool 3.7.1

- **HEAR RADIO fixed:** if the speakers you picked are busy or locked (for example Voicemeeter holding your monitor's audio), it now falls back to the Windows default and then other PC speakers (Voicemeeter Input etc.) and tells you which one it used. The MUTED/ON button always shows the real state, and a pop-up explains if no speakers would open.
- **POWER box** (speed bar): set your transmit power in watts by CAT - works from a remote PC. Each radio preset knows its maximum (FTX-1 100 W, IC-705 10 W, (tr)uSDX 5 W...); change it in Rig Setup > Radio / CAT.
- **CHAT no longer sends while you type.** Nothing goes out until you press Enter. Tick "Send as I type" if you want the old live mode.

## ZBM2 CW Tool 3.7.0

- **Tune the radio from the app** (for remote operators): roll the mouse wheel on the frequency (Shift = 1 kHz steps), use the -1k / -100 / -10 / +10 / +100 / +1k buttons under it, or click the frequency and type one (7030 or 7.030). Ctrl+arrows work too. Double-click a signal on the spectrum to move the radio so that station lands right on your tone.
- **HEAR RADIO ON PC**: plays the radio's audio through this computer's speakers, with a volume slider and a MUTED/ON button. Over Remote Desktop, AnyDesk or Chrome Remote Desktop you hear it on the computer you're sitting at. It never plays into the radio's own sound card. Pick the speakers in Rig Setup > Audio.
- **CLEAR FREQ** (next to SPOTS): finds an open spot to call CQ on your band - inside your privileges, away from every station the Reverse Beacon Network heard and from the usual QRP/club frequencies - tunes there and puts QRL? in NEXT so you ask first.

## ZBM2 CW Tool 3.6.4

- **The radio's mode is set for you:** CW (or DATA-U if you key with an audio tone) when the app connects, when you pick a BAND, and when you tune to a SPOT. If the radio is already in the right mode it's left alone. Turn it off in Rig Setup > CW Keying & PTT.
- SPOTS with audio-tone keying puts the dial below the station so it lands on your tone.

## ZBM2 CW Tool 3.6.3

- **GridTracker sees every station we copy**, not just the one you're working: each full callsign in ON FREQ goes to GridTracker's Call Roster and map (once a minute per station). A station picked from SPOTS shows up right away.

## ZBM2 CW Tool 3.6.2

- Picking a station in **SPOTS** starts fresh: copy, plain English, the THEM boxes and band-trouble notes clear, and their call is filled in. A finished contact you hadn't logged gets a "Log it now?" first.
- Everything typed in the boxes is in CAPITALS (lookups too: "Bob" shows as BOB).
- The red "QSY" (can't transmit here) note no longer hangs: it clears when you change frequency, after your next send, or after 20 seconds.

## ZBM2 CW Tool 3.6.1

- **GridTracker fixed:** GridTracker ignores decodes from a program that reports mode "CW", so the calls we copied never showed up. Live decodes now go to GridTracker under FT8 so it shows them on the map and in the Call Roster; logged contacts still go in as CW.

## ZBM2 CW Tool 3.6.0

- **Everything scales with the window.** Make the window bigger and all text, buttons and the spectrum grow with it - full screen on a big monitor is easy to read from across the desk.
- The frequency fills the top bar.
- **Quick tour** for new users after the Setup Wizard (10 short steps, Skip any time). Replay it from HELP > Take the tour.
- **Log accuracy:** the band and frequency come from when the contact started; when both reports and 73 are exchanged the app tells you to press LOG; moving on without logging asks "Log it now?" so no contact is lost; double-logging and same-band repeats within 15 minutes ask first.
- **SPOTS** are listed by frequency, low to high. Stations already in your log on that band are marked **LOGGED (dupe)**; ones you've tuned to this session say **been there**.
- Expert mode switch moved to Rig Setup > CW Keying & PTT.

## ZBM2 CW Tool 3.5.9

- Frequency is big and centered in the header.
- QRM / QRN / QSB no longer repeat in the copy: they show as a small chip next to COPY (NEXT still holds the "please repeat").
- New box above the copy: the station you're locked on - callsign, tone and speed. Calls only appear once copied in full (no more half calls like "DSE").
- Copy and PLAIN ENGLISH share the space evenly.

## ZBM2 CW Tool 3.5.8

- **Expert mode** (Rig Setup > CW Keying & PTT): send with your own paddle or keyer. The app never transmits, keeps decoding their side, fills in call / RST / name / QTH, and LOG still logs the contact (ADIF, GridTracker, QRZ/LoTW).
- SPOTS, HELP and Settings open one window each; clicking again brings it to the front.

## ZBM2 CW Tool 3.5.7

- **What's new** window after each update (also in HELP).
- Yaesu FT-991 / FT-991A preset: DTR keying on the Standard port, Hamlib TUNE, break-in falls back to FBKIN.

## ZBM2 CW Tool 3.5.6

- NEW VERSION button blinks until clicked.

## ZBM2 CW Tool 3.5.5

- Slow senders: speed down to 4 WPM (all-letter-pairs view), word spaces by timing below 10 WPM. Tested on a live 5 WPM station.

## ZBM2 CW Tool 3.5.4

- BAND goes to the bottom of your class's CW privileges (1 kHz in); listen-only bands say so. Band memory removed.

## ZBM2 CW Tool 3.5.3

- zBitx v2 preset: IC-746 CAT (#3023, 19200), tone keying in DIGI, CAT PTT.

## ZBM2 CW Tool 3.5.2

- (tr)uSDX preset: Hamlib #2055, 115200, tone keying in USB, CAT PTT, RTS off.

## ZBM2 CW Tool 3.5.1

- PRIVACY.md shown in the installer with per-feature checkboxes (install_options.json defaults); band-conditions toggle; exe version info; code signing policy in README.

## ZBM2 CW Tool 3.5.0

- Reverse Beacon Network: per-band activity in the BAND list, SPOTS window with click-to-tune.
- Their speed measured by DeepCW from its own letter timing; dit/dah strip from DeepCW letters; soft decoder not run with DeepCW.
- DSP thread can't die; no startup race; worker threads post to the UI queue.
- Finer fallback speed grid; UI smoke tests in CI.

## ZBM2 CW Tool 3.4.7

- Guard blocks TX when CAT is configured but not answering; audio keying checked at dial +/- tone; 60 m channel centres only.
- Rig Setup TUNE and wizard TX test go through the guard; no band change mid-TX; band memory follows the knob.
- Atomic config save; portable copies update via the download page.
- Tests for guard edges, updater version compare, band-conditions parser.

## ZBM2 CW Tool 3.4.6

- BAND list no longer stops the screen updating while its dropdown is open; UI pump survives a bad event.

## ZBM2 CW Tool 3.4.5

- THEIR SPEED: big changes must hold 6 s; post-pause speed jumps need two agreeing searches (25 WPM was read as 46).
- Optional speed trace (`debug_speed` in config.json -> zbm2cw_speed.log).

## ZBM2 CW Tool 3.4.4

- TUNE: find the radio's tuner command by Hamlib model for configs made before radio presets.

## ZBM2 CW Tool 3.4.3

- TUNE fix: raw CAT tuner commands go over rigctld's plain protocol (the extended one never answers W).

## ZBM2 CW Tool 3.4.2

- Live dit/dah strip drawn on the spectrum (transparent), letters spelled out above.

## ZBM2 CW Tool 3.4.1

- Startup update check (GitHub) with an orange NEW VERSION button; one-click update (Windows installer runs silently and reopens the app; git installs pull + restart).
- HELP > Check for updates; Rig Setup toggle.
- Stable download link: releases/latest/download/ZBM2-CW-Tool-Setup.exe

## ZBM2 CW Tool 3.4.0

- BAND list (CAT band change with per-band memory) and TUNE button (CAT tuner; carrier fallback for autotuners).
- HF band conditions as day/night dots (N0NBH), refreshed every 30 min.
- Live dit/dah strip over the spectrum: orange RX, red TX.
- Station line shows the real keying and PTT.

## ZBM2 CW Tool 3.3.1 - uConsole CM5

- uConsole CM5 support: installer reports board/OS, checks the CM5 overlay, warns on a CM5 without Wi-Fi.
- CI runs the installer and tests on ARM64 Debian Bookworm and Trixie.
- Neural decoder threads scale with the CPU; `neural_threads` override.

## ZBM2 CW Tool 3.3.0 - uConsole edition

**CW for people who can't copy CW yet. Putting competent operators on the net.**

### New
- **Neural CW decoder (DeepCW).** Copies 97% at -6 dB and 90% at -9 dB S/N on real band noise (the old decoder: 66% / 46%). Locks to the station you pick; silent on an empty frequency.
- **ClockworkPi uConsole (CM4) / Raspberry Pi.** One-line installer, automatic compact layout for 1280x720, Ctrl+1...8 instead of F-keys. Tested on ARM64 on every change.
- **Pick your radio** in the Setup Wizard: Yaesu FTX-1, FT-891, FT-857D, FT-817/818, FT-991A, Elecraft KX3, Xiegu G90, X6100, X6200, G7250*, Icom IC-7300, IC-705 - model, speed, CW keying and sound card filled in, plus a hookup note.
- **Update Hamlib** from inside the app (Rig Setup, or the wizard): newest official release, SHA-256 checked, installed in the app's own folder. No admin rights.
- **License guard** checkbox on the main screen (red GUARD OFF marker when off).
- **Emergency mode** (FCC 97.403 / 97.405): one red button lifts the callsign and license-guard blocks so anyone can transmit. Never stays on after a restart; the wizard offers it to people without a callsign.
- **HELP** button with a one-page quick start; CLEAR wipes everything; sounds off except the ZBM2 startup.
- New smooth skull logo everywhere.

### Fixed
- Startup crash while the decoder model loads; bottom controls cut off on short screens; tight keyer/bug letter spacing; speed lock-in on a new station.

\* The G7250 isn't in Hamlib yet: it starts as the X6200 (CI-V) - use Update Hamlib once it's added.

**Install:** Windows - download the Setup .exe below. uConsole / Raspberry Pi OS 64-bit:
```
curl -fsSL https://raw.githubusercontent.com/ko6ejv/zbm2-cw-tool/main/install_uconsole.sh | bash
```

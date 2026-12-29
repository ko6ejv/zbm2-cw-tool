# ZBM2 CW Tool - Stream Deck plugin

Big, live buttons for the CW Tool on an Elgato Stream Deck (any model). On a **Stream Deck +**, the four dial screens join into one live QSO display: what they are sending, who you are working, frequency, and a red **ON AIR** while you transmit.

## Install
1. Download **com.zbm2.cwtool.streamDeckPlugin** from the [latest release](https://github.com/ko6ejv/zbm2-cw-tool/releases/latest).
2. Double-click it. Stream Deck installs it (Stream Deck app 6.5 or newer).
3. In the Stream Deck app, open the **ZBM2 CW Tool** group on the right and drag buttons onto your keys.
4. Start the CW Tool. Keys that say *CW TOOL not running* light up as soon as it starts.

## Buttons
| Key | Does |
|---|---|
| SEND | Sends what is in the NEXT box (F1). Shows the start of it on the key |
| STOP | Stops sending (Esc) |
| CQ / ANSWER / REPORT / 73 / AGN? / QRS / MY CALL | The F2-F8 buttons |
| LOG / NEW | Log the contact / start a fresh one |
| TUNE | Up or down by 10 Hz, 100 Hz or 1 kHz (pick in the key's settings) |
| BAND | Next band up or down |
| HEAR | Hear the radio on this PC: on / muted |
| CLEAR FREQ | Finds an open spot to call CQ |
| MATCH | Send at their speed: on / off |
| STATUS | Frequency and their call. Turns red ON AIR while you send. Press = bring the CW Tool to the front |

## Stream Deck + dials
Put any of these on the dials. Together their screens show one wide QSO display.
| Dial | Turn | Push |
|---|---|---|
| Tune | tunes the radio | step 10 / 100 / 1k Hz |
| Speed | your sending speed | match their speed on/off |
| Band | band up / down | find a clear spot to CQ |
| Hear radio | volume | mute |

## How it connects
The plugin talks to the CW Tool on this computer only (`127.0.0.1:8737`). Nothing on your network can reach it, and web pages can't press buttons for you. Turn it off in **Rig Setup > Sounds & Chat > Stream Deck / button box control**.

Other button boxes can use the same port: `GET /state`, `POST /action` with header `X-ZBM2: 1` (see `control.py`).

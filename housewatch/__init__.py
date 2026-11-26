"""house-watch: look through a camera from a home server, detect people locally,
describe them with a local model, and alert on Telegram.

    config    Settings and how they are read from the environment
    core      the watching logic: when to look, what is an alert, what to report
    camera    getting frames and clips from a camera
    detect    finding people in a photo
    describe  describing a photo with a local model
    notify    channels the core reports to (Telegram today)
    members   who may use the Telegram bot
    cli       the command line (`python -m housewatch`)

`python -m housewatch --help` lists what can be run.
"""

__version__ = "0.1.0"

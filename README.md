# Local Mail

Your own mail and file system, laid out like Gmail and Google Drive. It runs on your computer and needs no
Google account, no subscription and nothing to install besides Python.

## Start it

1. Install [Python](https://www.python.org/downloads/) 3.9 or newer. On Windows, tick "Add Python to PATH".
2. Download this project: green **Code** button, then **Download ZIP**, and unzip it.
3. Open `start.bat` on Windows, `start.command` on a Mac, or run `./start.sh` on Linux.

Your browser opens at http://localhost:8025. Choose a password, then make your first business email.

## What works

**Mail:** as many business emails as you like, each with its own name and signature. Inbox, conversations, reply,
forward, drafts, attachments, stars, labels, archive, spam, bin, and search (`from:`, `to:`, `subject:`,
`is:unread`, `is:starred`, `has:attachment`).

**Drive:** folders, upload by button or drag and drop, previews, rename, move, star, search and bin. Save an
attachment to Drive, or attach a file from Drive.

## What doesn't work yet

**Mail to and from the outside world.** Addresses inside Local Mail can write to each other. Mail to anyone else
is kept in **Waiting to send** and is not sent. The next step needs a domain name you own (the part after the @)
and a way to send.

## Where your things are kept

In a `LocalMail` folder in your home folder, never in this project, so they can't end up on GitHub by accident.

- **Back up** that folder while Local Mail is stopped. There is no other copy.
- The password keeps others out of the app. It does not encrypt the folder: turn on BitLocker (Windows) or
  FileVault (Mac) for that.
- The app only answers on your own computer. Other devices can't reach it.

## For developers

Python standard library and plain JavaScript, no packages. `python3 -m localmail --help` lists the options.

    python3 -m unittest discover -s tests

# Windows sandbox follow-up

This old path stays because the installer and the validator refer to it.
The current incident record is [WINDOWS-SANDBOX.md](WINDOWS-SANDBOX.md).

On the affected native Windows setup, the elevated sandbox installs, but
thread creation can fail with the message `setup refresh had errors`. Do not
weaken or disable the required sandbox to work around it.

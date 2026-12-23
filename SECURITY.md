# Security policy

## Supported versions

Fixes go into the latest release. Older versions are not patched; upgrade to the latest one.

## Reporting a vulnerability

Email **ali@gallowforge.dev** with what you found, the version, and the steps to reproduce it. Please do not open a public issue for a vulnerability before it is fixed.

You will get an answer saying whether the report is accepted and what happens next. A fix is released as a new version, and the changelog credits the reporter unless you ask not to be named.

## What counts

Evalbench holds API keys in its environment, can spend API credits, and runs code that models wrote. These are in scope:

- reading an API key, or sending one to a server other than its provider's;
- getting past sign-in, or reaching the API from another site while sign-in is off;
- code in a model's answer opening a network connection, reading the data volume, outliving its run, or passing its tests without running them;
- a model's answer running script in the web app, or restyling or covering the judging controls;
- an export that runs as a formula in a spreadsheet.

The sandbox is a container setup with a system call filter, not a virtual machine. A kernel or container-runtime escape is a bug in that software, not in Evalbench, though a report that Evalbench makes one easier to reach is welcome. The security model in the [README](README.md#how-it-works) lists each layer and what it is for.

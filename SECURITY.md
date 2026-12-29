# Security policy

## Support

This project is shared as it is, with no support and no promise of a reply or a fix. If you find a flaw, stop using the part it affects, or fix it in your own copy: the licence allows that.

## What counts

Evalbench holds API keys in its environment, can spend API credits, and runs code that models wrote. These are in scope:

- reading an API key, or sending one to a server other than its provider's;
- getting past sign-in, or reaching the API from another site while sign-in is off;
- code in a model's answer opening a network connection, reading the data volume, outliving its run, or passing its tests without running them;
- a model's answer running script in the web app, or restyling or covering the judging controls;
- an export that runs as a formula in a spreadsheet.

The sandbox is a container setup with a system call filter, not a virtual machine. A kernel or container-runtime escape is a bug in that software, not in Evalbench. The security model in the [README](README.md#how-it-works) lists each layer and what it is for.

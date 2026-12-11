"""The header the web server adds to the owner's own read (core/web/lib/owner-private.mjs sets the same name): a read
without it never gets the owner's positions, strategies or accounts."""

OWNER_READ_HEADER = "x-marketmind-owner-read"

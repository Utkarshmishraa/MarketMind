"""F7-02: ONE user-facing wording for 'the Kite session is not usable today' (expired, rejected or never logged in).

Every surface that tells a person about it (MIA chart, Orchestrator charts and quote errors, provider health)
uses this text so the instruction never differs between screens. It always starts with 'Kite session expired'
because tests and a few consumers match on that prefix."""

KITE_LOGIN_MESSAGE = ("Kite session expired or not logged in today. Log in from MIA Settings → Connect Zerodha "
                      "(Kite needs a login every morning).")

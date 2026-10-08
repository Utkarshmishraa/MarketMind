// T-394.3: the desk's own alert rules, imported (never copied) so the Athena shell and the desk can never disagree on what is
// CRITICAL, which sound an event makes, mute / quiet / flood handling, the new-idea chime policy and the sound-owner election.
// alerts-fx.js is a UMD file: in a bundle (module.exports) only its pure part runs; its browser layer needs the desk page.
import fx from '../../../../../orchestrator/dashboard/alerts-fx.js';

export default fx;

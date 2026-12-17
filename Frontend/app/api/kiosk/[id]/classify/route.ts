// Reuse the bounded classifier proxy; the URL selects a server-resolved Kiosk,
// never a caller-supplied Location or configuration version.
export { POST, dynamic } from '../../../classify/route';

// Éanna Hub settings.
//
// FIREBASE: leave `firebase` as null to run in DEMO MODE (everything is saved in
// this browser only, nothing is shared). To go live, create a free Firebase
// project, add a Web app, and paste its config object here. See README.md.
window.HUB_CONFIG = {
  // Set firebase to null to go back to demo mode. Adding ?demo to the address also opens demo mode (saved in that browser only).
  firebase: /[?&]demo\b/.test(location.search) ? null : {
    apiKey: "AIzaSyBXiEQQ9zO2iI1ZckNvKoB3_Svx3NG2ifs",
    // Sign-in helper. Once tools/auth-helper is live at https://miloherbst07.github.io/__/auth/ (and that address is an
    // authorised redirect URI on the Google OAuth client), set selfHostedAuth to true: sign-in then works in
    // Safari and in the installed iPhone app too.
    authDomain: (window.HUB_SELF_AUTH = true) ? "miloherbst07.github.io" : "eanna-basketball-hub.firebaseapp.com",
    projectId: "eanna-basketball-hub",
    storageBucket: "eanna-basketball-hub.firebasestorage.app",
    messagingSenderId: "522029497668",
    appId: "1:522029497668:web:bc932242d12b6e4da06b11"
  },

  // Demo mode only: the club code coaches type to send a score-sheet.
  // In live mode the code is stored privately in Firebase (Admin › Settings).
  demoClubCode: "EANNA26",

  // Phone notifications (Web Push). Public half of the push key; the private half is the
  // VAPID_PRIVATE_KEY secret the sender (tools/send_push.py) uses on GitHub.
  pushKey: "BA10qiicnGoeGh505x9dfHXIeURCUHpHAbpug5RCwahHcB6AAkr84HqNSPgDgPRDYB8yZRKKqO-KfeBIzMFPByI",

  clubName: "Éanna Basketball",
  season: "2026/27"
};

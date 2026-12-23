// Google Apps Script: watches GD Quiet's status page for the Discord bot.
//
// Like the school status bot's watcher: this script does the polling, on Google's free
// time trigger, and the Worker (gdquiet-api.plugtopower.com) fetches nothing on a
// schedule. Every minute it reads the status page's two public files:
//
//   https://gd-quiet-status.instatus.com/summary.json         open incidents and maintenance
//   https://gd-quiet-status.instatus.com/v2/components.json   each part and how it is
//
// fingerprints the parts the bot shows, and only when that fingerprint moves POSTs to
// /v1/bot/status-hook. The Worker then reads the status page itself and edits the bot's
// status message, posts new incidents and replies to changed ones. So a status set on
// Instatus directly (or by its own monitors) reaches Discord within about a minute.
// (Changes made through GD Quiet's /admin go out right away without this script.)
//
// Once a day it also calls /v1/bot/daily-hook: the bot takes the "New to GD Quiet" role
// (from the server's onboarding) off everyone who joined more than 14 days ago.
//
// Setup (one time, a few minutes):
//   1. Go to https://script.google.com, New project, name it "gdquiet-status-watcher".
//   2. Replace the default Code.gs content with this file.
//   3. Project Settings (gear icon) > Script Properties > add:
//        WORKER_URL          = https://gdquiet-api.plugtopower.com
//        STATUS_HOOK_SECRET  = <the same secret as the Worker's STATUS_HOOK_SECRET>
//   4. In the editor, run setupTriggers() once and allow what it asks for (external
//      requests and triggers). Run it again after pasting an updated copy of this file:
//      it replaces the old triggers (checkStatus every minute, dailyCleanup once a day).
//   5. Run testPing() to check the Worker answers ({"ok":true,...}). Done: checkStatus()
//      now runs every minute, and the Executions page shows each run.
//
// Quota: 2 fetches a minute (2,880 a day), plus one hook call per change, well under the
// consumer Apps Script limit of 20,000 a day. Each run takes about a second.

var STATUS_PAGE = 'https://gd-quiet-status.instatus.com';
var USER_AGENT = 'GDQuiet-StatusWatcher (Google Apps Script)';

function checkStatus() {
  var props = PropertiesService.getScriptProperties();
  var workerUrl = props.getProperty('WORKER_URL');
  var secret = props.getProperty('STATUS_HOOK_SECRET');
  if (!workerUrl || !secret) {
    throw new Error('Set WORKER_URL and STATUS_HOOK_SECRET in Script Properties first.');
  }

  var responses = UrlFetchApp.fetchAll([
    { url: STATUS_PAGE + '/summary.json', headers: { 'User-Agent': USER_AGENT, Accept: 'application/json' }, muteHttpExceptions: true },
    { url: STATUS_PAGE + '/v2/components.json', headers: { 'User-Agent': USER_AGENT, Accept: 'application/json' }, muteHttpExceptions: true }
  ]);
  if (responses[0].getResponseCode() !== 200 || responses[1].getResponseCode() !== 200) {
    console.error('Status page answered ' + responses[0].getResponseCode() + ' / ' + responses[1].getResponseCode());
    return; // a hiccup: try again next minute
  }
  var summary, components;
  try {
    summary = JSON.parse(responses[0].getContentText());
    components = JSON.parse(responses[1].getContentText());
  } catch (e) {
    console.error('Status page answer was not JSON: ' + e);
    return;
  }

  var fingerprint = md5Hex(fingerprintText(summary, components));
  var previous = props.getProperty('fp_status');
  if (previous === fingerprint) return;

  var hook = UrlFetchApp.fetch(workerUrl.replace(/\/+$/, '') + '/v1/bot/status-hook', {
    method: 'post',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + secret },
    payload: '{}',
    muteHttpExceptions: true
  });
  var code = hook.getResponseCode();
  if (code >= 200 && code < 300) {
    // Only remembered once the Worker took it: if it was down, the next run tries again.
    props.setProperty('fp_status', fingerprint);
    console.log('Status page changed: the bot was told. ' + hook.getContentText());
  } else {
    console.error('Status hook failed: ' + code + ' ' + hook.getContentText());
  }
}

// What the bot shows, in a fixed order: each open incident or maintenance (id, name,
// status, impact) and each part (name, status). Times and descriptions are left out, so
// only a real change moves the fingerprint.
function fingerprintText(summary, components) {
  var lines = [];
  var incidents = [].concat(summary.activeIncidents || [], summary.activeMaintenances || []);
  incidents.forEach(function (i) {
    lines.push('i|' + [i.id, i.name, i.status, i.impact].join('|'));
  });
  (components.components || []).forEach(function (c) {
    lines.push('c|' + [c.name, c.status].join('|'));
  });
  lines.sort();
  return lines.join('\n');
}

function md5Hex(text) {
  var digest = Utilities.computeDigest(Utilities.DigestAlgorithm.MD5, text, Utilities.Charset.UTF_8);
  return digest.map(function (b) { return ('0' + ((b + 256) % 256).toString(16)).slice(-2); }).join('');
}

// Once a day: the bot takes "New to GD Quiet" off members who joined over 14 days ago.
function dailyCleanup() {
  var props = PropertiesService.getScriptProperties();
  var workerUrl = props.getProperty('WORKER_URL');
  var secret = props.getProperty('STATUS_HOOK_SECRET');
  if (!workerUrl || !secret) {
    throw new Error('Set WORKER_URL and STATUS_HOOK_SECRET in Script Properties first.');
  }
  var resp = UrlFetchApp.fetch(workerUrl.replace(/\/+$/, '') + '/v1/bot/daily-hook', {
    method: 'post',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + secret },
    payload: '{}',
    muteHttpExceptions: true
  });
  console.log('Daily cleanup: ' + resp.getResponseCode() + ' ' + resp.getContentText());
}

function setupTriggers() {
  ScriptApp.getProjectTriggers().forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger('checkStatus').timeBased().everyMinutes(1).create();
  ScriptApp.newTrigger('dailyCleanup').timeBased().everyDays(1).atHour(4).create();
  console.log('Triggers installed: checkStatus every minute, dailyCleanup every day around 4 AM.');
}

// Run by hand to check WORKER_URL and STATUS_HOOK_SECRET: the Worker brings the status
// message up to date (nothing changes if nothing did). Expect {"ok":true,...}.
function testPing() {
  var props = PropertiesService.getScriptProperties();
  var workerUrl = props.getProperty('WORKER_URL');
  var secret = props.getProperty('STATUS_HOOK_SECRET');
  if (!workerUrl || !secret) {
    console.error('Set WORKER_URL and STATUS_HOOK_SECRET in Script Properties first.');
    return;
  }
  var resp = UrlFetchApp.fetch(workerUrl.replace(/\/+$/, '') + '/v1/bot/status-hook', {
    method: 'post',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + secret },
    payload: '{}',
    muteHttpExceptions: true
  });
  console.log('Worker replied ' + resp.getResponseCode() + ': ' + resp.getContentText());
}

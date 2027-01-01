const SECRET = "CHANGE_ME";                          // same as MAILER_SECRET on Render
const APP_URL = "https://my-news-agent-q4js.onrender.com"; // no slash at the end
const TIME_ZONE = "Asia/Kolkata";

function sheet() {
  const p = PropertiesService.getScriptProperties();
  let id = p.getProperty("SHEET");
  if (!id) {
    const s = SpreadsheetApp.create("Top Five subscribers");
    s.getSheets()[0].appendRow(["email", "status", "token", "updated", "lastSent"]);
    id = s.getId();
    p.setProperty("SHEET", id);
  }
  return SpreadsheetApp.openById(id).getSheets()[0];
}
const out = t => ContentService.createTextOutput(t);
const today = () => Utilities.formatDate(new Date(), TIME_ZONE, "yyyy-MM-dd");

function doPost(e) {
  const d = JSON.parse(e.postData.contents);
  if (d.secret !== SECRET) return out("denied");
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sh = sheet(), rows = sh.getDataRange().getValues();
    if (d.action === "subscribe") {
      let i = rows.findIndex((r, n) => n && r[0] === d.email);
      if (i > 0 && rows[i][1] === "active") return out("ok");
      const p = PropertiesService.getScriptProperties();
      const key = "confirms-" + today(), used = Number(p.getProperty(key) || 0);
      if (i > 0 && rows[i][3] === today()) return out("ok"); // one confirmation per day
      if (used >= 20) return out("limit");
      const token = Utilities.getUuid();
      const link = APP_URL + "/confirm?token=" + token;
      MailApp.sendEmail({
        to: d.email,
        subject: "Confirm your Top Five subscription",
        body: "Confirm here: " + link + "\n\nDidn't sign up? Ignore this.",
        htmlBody: shell('<p style="font-size:18px">One click and you\'re in.</p><p><a href="' + link +
          '" style="display:inline-block;background:#ffd23f;color:#0c1130;padding:14px 28px;border-radius:999px;font-weight:bold;text-decoration:none">Confirm subscription</a></p><p style="color:#5a6286">Didn\'t sign up? Ignore this.</p>')
      });
      const row = [d.email, "pending", token, "'" + today(), "", d.domain || "All"];
      if (i > 0) sh.getRange(i + 1, 1, 1, 6).setValues([row]); else sh.appendRow(row);
      p.setProperty(key, String(used + 1));
      return out("ok");
    }
    const i = rows.findIndex((r, n) => n && r[2] === d.token);
    if (i < 1) return out("unknown");
    if (d.action === "confirm") {
      sh.getRange(i + 1, 2).setValue("active");
      if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === "welcome"))
        ScriptApp.newTrigger("welcome").timeBased().after(60000).create();
    }
    else if (d.action === "unsubscribe") sh.deleteRow(i + 1);
    else return out("unknown");
    return out("ok");
  } finally {
    lock.releaseLock();
  }
}

function shell(inner) {
  return '<div style="background:#f3f5fb;padding:16px;font-family:Arial,sans-serif;color:#0c1130">' +
    '<div style="max-width:600px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden">' +
    '<div style="background:#2b3cf0;color:#ffffff;padding:24px;font-size:28px;font-weight:bold">Top <span style="color:#ffd23f">Five</span></div>' +
    '<div style="padding:8px 24px 24px">' + inner + '</div></div></div>';
}

const NOTE = "From company job boards. Check eligibility on the apply page, and never pay to apply.";
const emptyNote = list => list === null ? "The job boards couldn't be loaded today." : "No matching verified India internship openings posted or updated in the last 7 days.";

// each subscriber gets up to 12 openings from the field they chose
function pick(list, field) {
  if (!list) return list;
  return list.filter(j => !field || field === "All" || j.domain === field).slice(0, 12);
}

function internText(list) {
  const body = list && list.length ? list.map(s => s.title + " (" + s.source + ")\n" +
    (s.summary ? s.summary + "\n" : "") + (s.when ? "Posted/updated: " + s.when + "\n" : "") +
    s.link).join("\n\n") : emptyNote(list);
  return "\n\nINTERNSHIP OPENINGS IN INDIA\n" + body + "\n" + NOTE;
}

function internHtml(list) {
  const body = list && list.length ? "<ul>" + list.map(s => '<li style="margin-bottom:12px"><a href="' + esc(s.link) + '">' +
    esc(s.title) + "</a><br><small>" + esc(s.source) + " · " + esc(s.summary) +
    (s.when ? " · posted/updated " + esc(s.when) : "") + "</small></li>").join("") + "</ul>"
    : "<p>" + emptyNote(list) + "</p>";
  return "<h3>Internship openings in India</h3>" + body + "<p><small>" + NOTE + "</small></p>";
}

// Run this to email yourself today's news right now
function sendTest() {
  const news = getStories(), me = Session.getEffectiveUser().getEmail();
  MailApp.sendEmail({to: me, subject: "Test: today's tech + internship openings",
    body: news.stories.map(s => s.title + "\n" + s.link).join("\n\n") + internText(pick(news.internships)),
    htmlBody: emailHtml(news.stories, APP_URL, pick(news.internships)).replace(">Unsubscribe<", ">Open website<")});
  console.log("Sent. Stories: " + news.stories.length + ", internship items: " +
    (news.internships === null ? "feed failed" : news.internships.length));
}

function emailHtml(stories, stop, interns) {
  const rows = stories.map((s, n) => '<tr><td valign="top" style="padding:20px 16px 20px 0;font-size:32px;font-weight:bold;color:#2b3cf0;border-bottom:1px solid #dde1f0">' +
    (n + 1) + '</td><td style="padding:20px 0;border-bottom:1px solid #dde1f0"><a href="' + esc(s.link) +
    '" style="font-size:19px;font-weight:bold;color:#0c1130;text-decoration:none">' + esc(s.title) + '</a>' +
    (s.summary ? '<div style="padding-top:6px;line-height:1.5">' + esc(s.summary) + '</div>' : '') +
    '<div style="padding-top:8px;font-size:13px;color:#5a6286">' + esc(s.source) + ' · <a href="' + esc(s.link) +
    '" style="color:#2b3cf0;font-weight:bold">Read full story</a></div></td></tr>').join("");
  return shell('<table width="100%" cellspacing="0" cellpadding="0">' + rows + '</table>' + internHtml(interns) +
    '<p style="font-size:13px"><a href="' + stop + '" style="color:#5a6286">Unsubscribe</a></p>');
}

function getStories() {
  for (let i = 0; i < 5; i++) {
    try {
      const r = UrlFetchApp.fetch(APP_URL + "/api/top", {muteHttpExceptions: true});
      if (r.getResponseCode() === 200) return JSON.parse(r.getContentText());
    } catch (e) {
      console.log("Website not reachable yet: " + e.message);
    }
    Utilities.sleep(30000); // free Render app waking up
  }
  throw new Error("Could not get news from the website");
}

const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

function sendDaily() {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    deliver();
  } catch (err) {
    MailApp.sendEmail(Session.getEffectiveUser().getEmail(), "Top Five: daily send failed",
      "Reason: " + err.message + "\nRun diagnose in Apps Script and check the log.");
    throw err;
  } finally {
    lock.releaseLock();
  }
}

function welcome() {
  ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === "welcome").forEach(t => ScriptApp.deleteTrigger(t));
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try { deliver(true); } finally { lock.releaseLock(); }
}

function deliver(onlyNew) {
  const sh = sheet(), rows = sh.getDataRange().getDisplayValues(), news = getStories(), stories = news.stories;
  for (let i = 1; i < rows.length; i++) {
    const [email, status, token, , lastSent, field] = rows[i];
    const jobs = pick(news.internships, field);
    if (status !== "active" || lastSent === today() || (onlyNew && lastSent)) continue;
    if (MailApp.getRemainingDailyQuota() < 1) break;
    const stop = APP_URL + "/unsubscribe?token=" + token;
    try {
    MailApp.sendEmail({
      to: email,
      subject: "Today's top 5: " + stories[0].title,
      body: stories.map((s, n) => (n + 1) + ". " + s.title + "\n" + s.link).join("\n\n") + internText(jobs) + "\n\nUnsubscribe: " + stop,
      htmlBody: emailHtml(stories, stop, jobs)
    });
    sh.getRange(i + 1, 5).setValue("'" + today());
    } catch (err) {
      console.error("row " + (i + 1) + ": " + err.message);
    }
  }
}

function setup() {
  const sh = sheet(), me = Session.getEffectiveUser().getEmail().toLowerCase();
  const i = sh.getDataRange().getDisplayValues().findIndex((r, n) => n && r[0] === me);
  if (i < 0) sh.appendRow([me, "active", Utilities.getUuid(), "'" + today(), ""]);
  else sh.getRange(i + 1, 2).setValue("active");
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === "sendDaily")
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger("sendDaily").timeBased().everyDays(1).atHour(7).nearMinute(0).inTimezone(TIME_ZONE).create();
  ScriptApp.newTrigger("sendDaily").timeBased().everyDays(1).atHour(8).nearMinute(0).inTimezone(TIME_ZONE).create();
}

// Run this if something is wrong, then read the log. Prints no addresses or secrets.
function diagnose() {
  console.log("APP_URL: " + APP_URL + " | timezone: " + TIME_ZONE + " | secret changed: " + (SECRET !== "CHANGE_ME"));
  ["/health", "/api/top"].forEach(path => {
    try {
      const r = UrlFetchApp.fetch(APP_URL + path, {muteHttpExceptions: true});
      console.log(path + " " + r.getResponseCode() + " " + r.getContentText().slice(0, 1500));
    } catch (e) {
      console.log(path + " failed: " + e.message);
    }
  });
  console.log("Triggers: " + ScriptApp.getProjectTriggers().map(t => t.getHandlerFunction()).join(", "));
  console.log("Emails left today: " + MailApp.getRemainingDailyQuota());
  console.log("Subscribers: " + sheet().getDataRange().getDisplayValues().slice(1).map(r => r[1] + " / " + r[4]).join("; "));
}

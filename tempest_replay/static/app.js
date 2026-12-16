"use strict";

const form = document.getElementById("replay-form");
const urlInput = document.getElementById("replay-url");
const urlError = document.getElementById("url-error");
const previewBtn = document.getElementById("preview-btn");
const statusBanner = document.getElementById("status-banner");
const previewSection = document.getElementById("preview-section");
const confirmHeading = document.getElementById("confirm-heading");
const stationTitle = document.getElementById("station-title");
const stationNameNote = document.getElementById("station-name-note");
const stationMeta = document.getElementById("station-meta");
const downloadBtn = document.getElementById("download-btn");
const monthlyBlock = document.getElementById("monthly-block");
const monthlyBody = document.getElementById("monthly-tbody");
const summaryBody = document.getElementById("summary-tbody");

let activeCanonicalUrl = "";
let activeFilename = "tempest-replay.zip";
let hasBlurredUrl = false;

function setInputError(message) {
  if (message) {
    urlError.textContent = message;
    urlError.hidden = false;
    urlInput.setAttribute("aria-invalid", "true");
    urlInput.setAttribute("aria-describedby", "url-help url-error");
  } else {
    urlError.hidden = true;
    urlInput.setAttribute("aria-invalid", "false");
    urlInput.setAttribute("aria-describedby", "url-help");
  }
}

function setBanner(message, isError) {
  if (!message) {
    statusBanner.hidden = true;
    statusBanner.textContent = "";
    statusBanner.classList.remove("is-error");
    statusBanner.setAttribute("role", "status");
    return;
  }
  statusBanner.textContent = message;
  statusBanner.classList.toggle("is-error", Boolean(isError));
  statusBanner.setAttribute("role", isError ? "alert" : "status");
  statusBanner.hidden = false;
}

function validateInputValue() {
  const raw = urlInput.value.trim();
  if (!raw) {
    setInputError("Please paste your Tempest Replay URL.");
    return false;
  }
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    setInputError(
      "Please enter a valid URL starting with https://replay.tempestwx.com/."
    );
    return false;
  }
  if (
    parsed.hostname === "tempestwx.com" ||
    parsed.hostname === "www.tempestwx.com"
  ) {
    setInputError(
      "Station page URLs do not contain public Replay links. Open the Replay banner on your station page and paste the https://replay.tempestwx.com/... link."
    );
    return false;
  }
  if (parsed.protocol !== "https:" || parsed.hostname !== "replay.tempestwx.com") {
    setInputError(
      "URL must start with https://replay.tempestwx.com/<year>/r/<token>."
    );
    return false;
  }
  setInputError("");
  return true;
}

function appendMetaItem(label, value) {
  const wrapper = document.createElement("div");
  wrapper.className = "meta-item";
  const dt = document.createElement("dt");
  dt.textContent = label;
  const dd = document.createElement("dd");
  dd.textContent = value;
  wrapper.append(dt, dd);
  stationMeta.append(wrapper);
}

function createTextCell(tagName, value, scope) {
  const cell = document.createElement(tagName);
  if (scope) {
    cell.setAttribute("scope", scope);
  }
  cell.textContent = value === null || value === undefined || value === "" ? "-" : String(value);
  return cell;
}

function renderPreview(data) {
  const station = data.station || {};
  const location = station.location || {};
  const period = station.period || {};
  const units = station.units || {};
  const observations = station.observations || {};

  activeCanonicalUrl = data.canonical_url || "";
  activeFilename = data.filename || "tempest-replay.zip";

  stationTitle.textContent = station.display_name || "Unknown Station";
  if (station.name_from_location) {
    stationNameNote.textContent =
      "Tempest omitted a custom station name in this public Replay payload, so location is shown instead.";
    stationNameNote.hidden = false;
  } else {
    stationNameNote.hidden = true;
    stationNameNote.textContent = "";
  }

  stationMeta.replaceChildren();
  appendMetaItem("Location", location.place || "Not provided");
  if (location.metro) {
    appendMetaItem("Metro", location.metro);
  }
  appendMetaItem("Online Since", location.online_since || "Not provided");
  appendMetaItem(
    "Reporting Period",
    period.start && period.end
      ? `${period.start} to ${period.end}`
      : "Not provided"
  );
  appendMetaItem(
    "Units",
    `${units.temp || ""}, ${units.precip || ""}, ${units.sunshine || ""}`
  );
  if (observations.count !== null && observations.count !== undefined) {
    appendMetaItem(
      "Observations",
      Number(observations.count).toLocaleString("en-US")
    );
  }
  appendMetaItem("ZIP Filename", activeFilename);

  monthlyBody.replaceChildren();
  const monthlyRows = Array.isArray(data.monthly_rows) ? data.monthly_rows : [];
  if (monthlyRows.length > 0) {
    for (const row of monthlyRows) {
      const tr = document.createElement("tr");
      tr.append(
        createTextCell("th", row.month, "row"),
        createTextCell("td", row.avg_high),
        createTextCell("td", row.avg_low),
        createTextCell("td", row.avg),
        createTextCell("td", row.days),
        createTextCell("td", row.unit)
      );
      monthlyBody.append(tr);
    }
    monthlyBlock.hidden = false;
  } else {
    monthlyBlock.hidden = true;
  }

  summaryBody.replaceChildren();
  const summaryRows = Array.isArray(data.summary_rows) ? data.summary_rows : [];
  for (const row of summaryRows) {
    const tr = document.createElement("tr");
    tr.append(
      createTextCell("th", row.section, "row"),
      createTextCell("td", row.metric),
      createTextCell("td", row.value),
      createTextCell("td", row.unit),
      createTextCell("td", row.date_start),
      createTextCell("td", row.date_end),
      createTextCell("td", row.notes)
    );
    summaryBody.append(tr);
  }

  previewSection.hidden = false;
  confirmHeading.focus();
}

function parseFilenameHeader(headerValue, fallback) {
  if (!headerValue) {
    return fallback;
  }
  const match = /filename="([^"]+)"/.exec(headerValue);
  return match && match[1] ? match[1] : fallback;
}

urlInput.addEventListener("blur", () => {
  hasBlurredUrl = true;
  if (urlInput.value.trim() !== "") {
    validateInputValue();
  }
});

urlInput.addEventListener("input", () => {
  if (hasBlurredUrl && urlInput.getAttribute("aria-invalid") === "true") {
    validateInputValue();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  hasBlurredUrl = true;
  if (!validateInputValue()) {
    urlInput.focus();
    return;
  }

  setBanner("Fetching Tempest Replay page...", false);
  previewBtn.disabled = true;

  try {
    const response = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: urlInput.value.trim() }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      previewSection.hidden = true;
      setBanner(payload.error || "Could not load Replay data.", true);
      return;
    }
    setBanner("", false);
    renderPreview(payload);
  } catch {
    previewSection.hidden = true;
    setBanner("Network error while contacting the server.", true);
  } finally {
    previewBtn.disabled = false;
  }
});

downloadBtn.addEventListener("click", async () => {
  if (!activeCanonicalUrl) {
    setBanner("Please preview a station URL before downloading.", true);
    return;
  }

  downloadBtn.disabled = true;
  setBanner("Building ZIP archive...", false);

  try {
    const response = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: activeCanonicalUrl }),
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      setBanner(payload.error || "Download failed.", true);
      return;
    }
    const blob = await response.blob();
    const filename = parseFilenameHeader(
      response.headers.get("Content-Disposition"),
      activeFilename
    );
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(objectUrl);
    setBanner(`Downloaded ${filename}.`, false);
  } catch {
    setBanner("Network error while downloading the ZIP archive.", true);
  } finally {
    downloadBtn.disabled = false;
  }
});

"use strict";
// S3 ObjectCreated trigger on the photos bucket. A presigned PUT URL cannot limit the size of
// the upload, so this deletes any photo over MAX_PHOTO_BYTES as soon as it lands (S3 reports the
// size in the event; nothing is downloaded). Keys outside projects/ are ignored.
// Matches MAX_PHOTO_BYTES in api/routes.py. See docs/decisions.md.

const MAX_PHOTO_BYTES = 10 * 1024 * 1024;
const PREFIX = "projects/";

exports.MAX_PHOTO_BYTES = MAX_PHOTO_BYTES;

// S3 event keys are URL-encoded, with spaces as "+". Null if the encoding is broken.
function decodeKey(key) {
  try {
    return decodeURIComponent(String(key).replace(/\+/g, " "));
  } catch {
    return null;
  }
}

/**
 * The objects to delete: [{bucket, key, size}] for every oversized photo in the event, and the
 * number of records whose key could not be read (never silently skipped: the handler fails).
 */
function scan(event) {
  const out = [];
  let unreadable = 0;
  for (const record of (event && event.Records) || []) {
    const s3 = record && record.s3;
    if (!s3 || !s3.bucket || !s3.object) continue;
    if (typeof record.eventName !== "string" || !record.eventName.startsWith("ObjectCreated:")) continue;
    const key = decodeKey(s3.object.key);
    const size = s3.object.size;
    if (key === null) {
      unreadable += 1;
      continue;
    }
    if (!key.startsWith(PREFIX)) continue;
    // A missing or odd size is treated as too large: unknown uploads are not kept.
    if (typeof size === "number" && Number.isFinite(size) && size >= 0 && size <= MAX_PHOTO_BYTES) continue;
    out.push({ bucket: s3.bucket.name, key, size });
  }
  return { doomed: out, unreadable };
}

exports.scan = scan;

/**
 * Handler around an injected delete call, so tests need no AWS SDK. Every delete is tried even
 * if one fails; then any failure (or unreadable key) throws, so Lambda retries the event and in
 * the end sends it to the failure queue instead of leaving an oversized photo unnoticed.
 */
exports.makeHandler = (deleteObject) => async (event) => {
  const { doomed, unreadable } = scan(event);
  const results = await Promise.allSettled(doomed.map((o) => deleteObject(o.bucket, o.key)));
  let failed = 0;
  results.forEach((r, i) => {
    const o = doomed[i];
    if (r.status === "fulfilled") {
      console.log(JSON.stringify({ deleted: o.key, size: o.size, limit: MAX_PHOTO_BYTES }));
    } else {
      failed += 1;
      console.error(JSON.stringify({ delete_failed: o.key, error: String(r.reason && r.reason.name) }));
    }
  });
  if (failed || unreadable) {
    throw new Error(`photo guard: ${failed} delete(s) failed, ${unreadable} unreadable key(s)`);
  }
  return { deleted: doomed.length };
};

let client;
exports.handler = async (event) => {
  // The Lambda Node.js runtime ships AWS SDK v3; loaded only when deployed.
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { S3Client, DeleteObjectCommand } = require("@aws-sdk/client-s3");
  client = client || new S3Client({});
  return exports.makeHandler((Bucket, Key) => client.send(new DeleteObjectCommand({ Bucket, Key })))(event);
};

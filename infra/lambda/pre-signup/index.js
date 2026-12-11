"use strict";
// Cognito pre sign-up trigger. Only Indian mobile numbers (+91, then 10 digits starting 6-9)
// may sign up, so nobody can use our pool to send verification SMS to premium-rate numbers
// abroad ("SMS pumping"). Anything unexpected is refused. See docs/decisions.md.

const INDIAN_MOBILE = /^\+91[6-9][0-9]{9}$/;
const ALLOWED_SOURCES = new Set(["PreSignUp_SignUp", "PreSignUp_AdminCreateUser"]);

exports.INDIAN_MOBILE = INDIAN_MOBILE;

exports.handler = async (event) => {
  const source = event && event.triggerSource;
  const attrs = (event && event.request && event.request.userAttributes) || {};
  const phone = attrs.phone_number;
  if (!ALLOWED_SOURCES.has(source) || typeof phone !== "string" || !INDIAN_MOBILE.test(phone)) {
    // Cognito shows this text to the caller as "PreSignUp failed with error ...".
    throw new Error("Sign-up is open to Indian mobile numbers (+91) only.");
  }
  return event; // no auto-confirm: the SMS code still has to be entered
};

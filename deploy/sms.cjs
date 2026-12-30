// Isolated, socket-activated helper. Admin verification remains bound to the configured recipient.
const {
  default: Client,
  SendSmsVerifyCodeRequest,
  CheckSmsVerifyCodeRequest,
} = require("@alicloud/dypnsapi20170525");
const { $OpenApiUtil } = require("@alicloud/openapi-core");
const env = process.env;
const config = new $OpenApiUtil.Config({
  accessKeyId: env.ALIYUN_ACCESS_KEY_ID,
  accessKeySecret: env.ALIYUN_ACCESS_KEY_SECRET,
  regionId: "cn-hangzhou",
  readTimeout: 7000,
  connectTimeout: 4000,
});
const client = new Client(config);
async function run(line) {
  const { task, code, phone } = JSON.parse(line);
  const member = task === "member-send";
  if (member && (typeof phone !== "string" || !/^\d{6}$/.test(code))) return "FAIL";
  const phoneNumber = member ? phone : env.RADAR_ADMIN_PHONE;
  if (!/^1[3-9][0-9]{9}$/.test(phoneNumber)) return "ERROR";
  if (task === "send" || member) {
    const res = await client.sendSmsVerifyCode(
      new SendSmsVerifyCodeRequest({
        phoneNumber,
        signName: env.ALIYUN_PNVS_SIGN_NAME,
        templateCode: env.ALIYUN_PNVS_TEMPLATE_CODE,
        templateParam: JSON.stringify({ code: member ? code : "##code##", min: "5" }),
        codeLength: 6,
        codeType: 1,
        validTime: 300,
        interval: 60,
        duplicatePolicy: 1,
      }),
    );
    if (res.body?.code !== "OK") throw { code: res.body?.code };
    return "PASS";
  }
  if (task !== "verify" || !/^\d{6}$/.test(code)) return "FAIL";
  const res = await client.checkSmsVerifyCode(
    new CheckSmsVerifyCodeRequest({ phoneNumber, verifyCode: code }),
  );
  if (res.body?.code !== "OK") throw { code: res.body?.code };
  return res.body.model?.verifyResult === "PASS" ? "PASS" : "FAIL";
}
const input = require("node:readline").createInterface({
  input: process.stdin,
});
input.once("line", async (line) => {
  let result = "ERROR";
  try {
    result = await run(line);
  } catch (err) {
    const reason = String(err.code || err.data?.Code || "");
    if (/FREQUENCY|LIMIT/i.test(reason)) result = "LIMIT";
    if (/ValidateFail/i.test(reason)) result = "FAIL";
  }
  process.stdout.write(result + "\n", () => process.exit(0));
});

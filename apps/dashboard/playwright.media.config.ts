import config from "./playwright.config";

export default { ...config, testMatch: "media.live.ts", timeout: 65000 };

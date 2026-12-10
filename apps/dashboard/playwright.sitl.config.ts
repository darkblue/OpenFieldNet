import config from "./playwright.config";

export default { ...config, testMatch: "sitl.live.ts" };

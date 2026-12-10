import config from "./playwright.config";

export default { ...config, testMatch: "review.live.ts" };

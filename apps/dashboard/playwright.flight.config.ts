import config from "./playwright.config";

export default { ...config, testMatch: ["flight.live.ts", "communication.live.ts"] };

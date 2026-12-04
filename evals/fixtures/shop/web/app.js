// Shop frontend entry point.
import { formatDate } from "./format.js";

export function start() {
  console.log("app started");
  console.log("Wellcome to the shop");
  document.title = "Shop - " + formatDate(new Date());
}

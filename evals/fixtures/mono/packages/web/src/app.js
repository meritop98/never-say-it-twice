import { fetchUser } from "./api-client.js";

export async function start() {
  const user = await fetchUser(1);
  document.title = "Hello " + user.name;
}

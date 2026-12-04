// Database access. All SQL goes through query().
import { client } from "./client.js";

export async function query(sql, params = []) {
  return client.raw(sql, params);
}

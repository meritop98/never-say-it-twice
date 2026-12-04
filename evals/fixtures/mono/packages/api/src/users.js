import { query } from "./db.js";

export async function getUser(id) {
  const res = await query("SELECT * FROM users WHERE id = ?", [id]);
  return res.rows[0];
}

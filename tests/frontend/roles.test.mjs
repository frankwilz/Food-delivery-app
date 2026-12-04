import test from "node:test";
import assert from "node:assert/strict";
import { REPORTING_ROLES, ROLES, canViewReports, hasRole, isManager } from "../../frontend/roles.mjs";

const account = (role) => ({ id: 1, role });

test("the role names match the API's", () => {
  assert.deepEqual(Object.values(ROLES), ["customer", "manager", "driver"]);
  assert.ok(Object.isFrozen(ROLES));
});

test("hasRole accepts any of several roles and nobody when signed out", () => {
  assert.equal(hasRole(account("driver"), ROLES.MANAGER, ROLES.DRIVER), true);
  assert.equal(hasRole(account("customer"), ROLES.MANAGER, ROLES.DRIVER), false);
  assert.equal(hasRole(null, ROLES.CUSTOMER), false);
  assert.equal(hasRole(undefined, ROLES.CUSTOMER), false);
});

test("isManager is true only for a manager", () => {
  assert.equal(isManager(account("manager")), true);
  for (const user of [account("customer"), account("driver"), null]) assert.equal(isManager(user), false);
});

test("only managers can view reports", () => {
  assert.deepEqual(REPORTING_ROLES, ["manager"]);
  assert.equal(canViewReports(account("manager")), true);
  assert.equal(canViewReports(account("customer")), false);
  assert.equal(canViewReports(account("driver")), false);
  assert.equal(canViewReports(null), false);
  assert.equal(canViewReports(undefined), false);
});

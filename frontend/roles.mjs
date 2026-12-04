// Every account role, mirroring ROLES in app/schemas/customer.py (tests/test_roles.py checks they match).
// Pages compare against these names, never the strings, so a typo is a load error instead of a check
// that silently never matches. These checks only decide what a page shows: the API checks the role
// on every request.
export const ROLES = Object.freeze({ CUSTOMER: "customer", MANAGER: "manager", DRIVER: "driver" });

export const hasRole = (user, ...roles) => roles.includes(user?.role);
export const isManager = (user) => hasRole(user, ROLES.MANAGER);

// Who may see the reports page. Mirrors REPORTING_ROLES in app/api/dependencies.py (#123: managers only).
export const REPORTING_ROLES = Object.freeze([ROLES.MANAGER]);
export const canViewReports = (user) => hasRole(user, ...REPORTING_ROLES);

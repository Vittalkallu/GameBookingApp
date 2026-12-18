import { createBrowserRouter } from "react-router";

import { RequireAuth, RequireGuest, RequireOwner } from "@/auth/guards";
import { Layout } from "@/components/Layout";
import { AccountPage } from "@/pages/Account";
import { AdminUsersPage } from "@/pages/admin/Users";
import {
  CheckEmailPage,
  ForgotPasswordPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from "@/pages/EmailFlows";
import { HomePage, NotFoundPage } from "@/pages/Home";
import { LegalPage } from "@/pages/Legal";
import { LoginPage } from "@/pages/Login";
import { OnboardingPage } from "@/pages/Onboarding";
import { SignupPage } from "@/pages/Signup";
import { TwoStepPage } from "@/pages/TwoStep";

export const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <HomePage /> },
      { path: "/legal/:kind", element: <LegalPage /> },
      { path: "/verify-email", element: <VerifyEmailPage /> },
      { path: "/reset-password", element: <ResetPasswordPage /> },
      { path: "/check-email", element: <CheckEmailPage /> },
      { path: "/forgot-password", element: <ForgotPasswordPage /> },
      {
        element: <RequireGuest />,
        children: [
          { path: "/login", element: <LoginPage /> },
          { path: "/signup", element: <SignupPage /> },
        ],
      },
      {
        element: <RequireAuth />,
        children: [
          { path: "/onboarding", element: <OnboardingPage /> },
          { path: "/account", element: <AccountPage /> },
          { path: "/account/two-step", element: <TwoStepPage /> },
          {
            element: <RequireOwner />,
            children: [{ path: "/admin/users", element: <AdminUsersPage /> }],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);

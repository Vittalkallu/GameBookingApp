import { createBrowserRouter } from "react-router";

import { RequireAuth, RequireGuest, RequireOwner } from "@/auth/guards";
import { Layout } from "@/components/Layout";
import { AcceptInvitePage } from "@/pages/AcceptInvite";
import { AccountPage } from "@/pages/Account";
import { AdminFacilitiesPage, AdminFacilityReviewPage } from "@/pages/admin/Facilities";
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
import { CourtsPage } from "@/pages/manage/Courts";
import { DetailsPage } from "@/pages/manage/Details";
import { FacilityLayout } from "@/pages/manage/FacilityLayout";
import { MyFacilitiesPage } from "@/pages/manage/MyFacilities";
import { OverviewPage } from "@/pages/manage/Overview";
import { PhotosPage } from "@/pages/manage/Photos";
import { PricingPage } from "@/pages/manage/Pricing";
import { SchedulePage } from "@/pages/manage/Schedule";
import { TeamPage } from "@/pages/manage/Team";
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
          { path: "/invites/accept", element: <AcceptInvitePage /> },
          { path: "/manage", element: <MyFacilitiesPage /> },
          {
            path: "/manage/:facilityId",
            element: <FacilityLayout />,
            children: [
              { index: true, element: <OverviewPage /> },
              { path: "details", element: <DetailsPage /> },
              { path: "photos", element: <PhotosPage /> },
              { path: "courts", element: <CourtsPage /> },
              { path: "schedule", element: <SchedulePage /> },
              { path: "pricing", element: <PricingPage /> },
              { path: "team", element: <TeamPage /> },
            ],
          },
          {
            element: <RequireOwner />,
            children: [
              { path: "/admin/users", element: <AdminUsersPage /> },
              { path: "/admin/facilities", element: <AdminFacilitiesPage /> },
              { path: "/admin/facilities/:facilityId", element: <AdminFacilityReviewPage /> },
            ],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);

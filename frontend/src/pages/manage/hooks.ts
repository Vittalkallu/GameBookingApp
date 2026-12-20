import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useOutletContext } from "react-router";

import { api, unwrap, type Schemas } from "@/api/client";

export type Facility = Schemas["FacilityOut"];
export type Court = Schemas["CourtOut"];

export const facilityKey = (id: string) => ["facility", id] as const;
export const courtsKey = (id: string) => ["facility", id, "courts"] as const;

export function useFacilityQuery(id: string) {
  return useQuery({
    queryKey: facilityKey(id),
    queryFn: () =>
      unwrap(api.GET("/facilities/{facility_id}", { params: { path: { facility_id: id } } })),
  });
}

export function useCourts(facilityId: string) {
  return useQuery({
    queryKey: courtsKey(facilityId),
    queryFn: () =>
      unwrap(
        api.GET("/facilities/{facility_id}/courts", {
          params: { path: { facility_id: facilityId } },
        }),
      ),
  });
}

/** Refresh everything under a facility (details, readiness, courts, pricing…). */
export function useRefreshFacility(facilityId: string) {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["facility", facilityId] });
}

export interface FacilityContext {
  facility: Facility;
  isManager: boolean;
  /** Managers can edit unless the platform owner has suspended the facility. */
  canEdit: boolean;
}

export function useFacility(): FacilityContext {
  return useOutletContext<FacilityContext>();
}

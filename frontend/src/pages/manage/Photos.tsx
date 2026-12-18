import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { Alert, Button, Card, EmptyState, TextField } from "@/components/ui";

import { useFacility, useRefreshFacility } from "./hooks";

type Photo = Schemas["PhotoOut"];
const ACCEPT = "image/jpeg,image/png,image/webp";
const MAX_MB = 5;

export function PhotosPage() {
  const { facility, canEdit } = useFacility();
  const refresh = useRefreshFacility(facility.id);
  const fileRef = useRef<HTMLInputElement>(null);
  const [caption, setCaption] = useState("");
  const [error, setError] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("caption", caption.trim());
      return unwrap(
        api.POST("/facilities/{facility_id}/photos", {
          params: { path: { facility_id: facility.id } },
          // FormData is sent as multipart/form-data; the browser sets the boundary.
          body: form as unknown as Schemas["Body_upload_photo_api_v1_facilities__facility_id__photos_post"],
        }),
      );
    },
    onSuccess: () => {
      setCaption("");
      if (fileRef.current) fileRef.current.value = "";
      void refresh();
    },
  });

  const onUpload = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const file = fileRef.current?.files?.[0];
    if (!file) return setError("Choose a photo to upload.");
    if (file.size > MAX_MB * 1024 * 1024) return setError(`Photos can be at most ${MAX_MB} MB.`);
    upload.mutate(file);
  };

  return (
    <div className="flex flex-col gap-6">
      {canEdit && (
        <Card>
          <h2 className="mb-1 text-xl font-semibold">Add a photo</h2>
          <p className="mb-4 text-slate-700">
            JPEG, PNG or WebP up to {MAX_MB} MB. We remove location data and other metadata.
          </p>
          <form onSubmit={onUpload} className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <label htmlFor="photo-file" className="font-medium text-slate-900">
                Photo
              </label>
              <input
                id="photo-file"
                ref={fileRef}
                type="file"
                accept={ACCEPT}
                className="min-h-11 rounded-lg border border-slate-400 bg-white px-3 py-2"
              />
            </div>
            <TextField
              label="Description (alt text)"
              hint="Describe the photo for people using screen readers."
              maxLength={200}
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
            />
            {(error || upload.error) && (
              <div className="sm:col-span-2">
                <Alert>{error ?? errorMessage(upload.error)}</Alert>
              </div>
            )}
            <div className="sm:col-span-2">
              <Button type="submit" loading={upload.isPending}>
                Upload photo
              </Button>
            </div>
          </form>
        </Card>
      )}

      {facility.photos.length === 0 ? (
        <EmptyState title="No photos yet">Photos help players choose your facility.</EmptyState>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-label="Photos">
          {facility.photos.map((p, i) => (
            <PhotoCard key={p.id} photo={p} isCover={i === 0} canEdit={canEdit} />
          ))}
        </ul>
      )}
    </div>
  );
}

function PhotoCard({
  photo,
  isCover,
  canEdit,
}: {
  photo: Photo;
  isCover: boolean;
  canEdit: boolean;
}) {
  const { facility } = useFacility();
  const refresh = useRefreshFacility(facility.id);
  const [caption, setCaption] = useState(photo.caption);
  const path = { facility_id: facility.id, photo_id: photo.id };
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PATCH("/facilities/{facility_id}/photos/{photo_id}", {
          params: { path },
          body: { caption },
        }),
      ),
    onSuccess: () => void refresh(),
  });
  const cover = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/facilities/{facility_id}/photos/{photo_id}/cover", { params: { path } })),
    onSuccess: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/facilities/{facility_id}/photos/{photo_id}", { params: { path } })),
    onSuccess: () => void refresh(),
  });
  const err = save.error ?? cover.error ?? remove.error;
  const alt = photo.caption || `Photo of ${facility.name}`;

  return (
    <li className="flex flex-col gap-3 rounded-xl bg-white p-3 ring-1 ring-slate-200">
      <img
        src={photo.url}
        alt={alt}
        width={photo.width}
        height={photo.height}
        loading="lazy"
        className="aspect-[4/3] w-full rounded-lg object-cover"
      />
      {isCover && <p className="text-sm font-semibold text-green-900">Cover photo</p>}
      {canEdit && (
        <>
          <TextField
            label="Description"
            maxLength={200}
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              loading={save.isPending}
              disabled={caption === photo.caption}
              onClick={() => save.mutate()}
            >
              Save<span className="sr-only"> description</span>
            </Button>
            {!isCover && (
              <Button variant="secondary" loading={cover.isPending} onClick={() => cover.mutate()}>
                Make cover
              </Button>
            )}
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => {
                if (window.confirm("Delete this photo?")) remove.mutate();
              }}
            >
              Delete<span className="sr-only"> photo: {alt}</span>
            </Button>
          </div>
        </>
      )}
      {err && <Alert>{errorMessage(err)}</Alert>}
    </li>
  );
}

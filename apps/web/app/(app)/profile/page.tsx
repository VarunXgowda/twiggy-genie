"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import { ErrorState } from "@/components/ui/ErrorState";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  CANONICAL_ALLERGENS,
  CITY_VALUES,
  DIET_VALUES,
  type CityValue,
  type DietValue,
} from "@/lib/types";

export default function ProfilePage() {
  const { profile, user, refreshProfile, setProfile, logout } = useAuth();

  const [loading, setLoading] = useState(!profile);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [diet, setDiet] = useState<DietValue>("veg");
  const [city, setCity] = useState<CityValue>("Bengaluru");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [customAllergens, setCustomAllergens] = useState("");
  const [address, setAddress] = useState("");
  const [budget, setBudget] = useState("");

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [logoutModalOpen, setLogoutModalOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const canonicalSet = new Set<string>(CANONICAL_ALLERGENS);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError(null);
    refreshProfile()
      .catch((err: unknown) => {
        if (!active) return;
        setLoadError(
          err instanceof ApiError ? err.message : "Could not load your profile.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refreshProfile]);

  useEffect(() => {
    if (!profile) return;
    setName(profile.name);
    if (DIET_VALUES.includes(profile.diet as DietValue)) {
      setDiet(profile.diet as DietValue);
    }
    if (CITY_VALUES.includes(profile.city as CityValue)) {
      setCity(profile.city as CityValue);
    }
    setAllergens(profile.allergens.filter((a) => canonicalSet.has(a)));
    setCustomAllergens(
      profile.allergens.filter((a) => !canonicalSet.has(a)).join(", "),
    );
    setAddress(profile.address);
    setBudget(profile.default_budget !== null ? String(profile.default_budget) : "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile]);

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item],
    );
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaveError(null);
    setSaveSuccess(false);

    const extras = customAllergens
      .split(",")
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    const mergedAllergens = Array.from(new Set([...allergens, ...extras]));

    let parsedBudget: number | null = null;
    if (budget.trim()) {
      const value = Number(budget.trim());
      if (!Number.isInteger(value) || value <= 0) {
        setSaveError("Default budget must be a positive whole number.");
        return;
      }
      parsedBudget = value;
    }

    setSaving(true);
    try {
      const updated = await apiClient.patchProfile({
        name: name.trim(),
        diet,
        allergens: mergedAllergens,
        address: address.trim(),
        city,
        default_budget: parsedBudget,
      });
      setProfile(updated);
      setSaveSuccess(true);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.isValidationError && err.fieldErrors.length > 0) {
          setSaveError(err.fieldErrors[0].msg);
        } else {
          setSaveError(err.message);
        }
      } else {
        setSaveError("Could not save profile changes.");
      }
    } finally {
      setSaving(false);
    }
  }

  async function handleConfirmLogout() {
    setLoggingOut(true);
    await logout();
  }

  if (loading && !profile) {
    return <LoadingState label="Loading your profile…" />;
  }

  if (loadError && !profile) {
    return (
      <ErrorState
        title="Profile unavailable"
        message={loadError}
        onRetry={() => void refreshProfile()}
      />
    );
  }

  const unknownAllergens = (profile?.allergens ?? []).filter((a) => !canonicalSet.has(a));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink">Profile</h1>
          <p className="mt-1 text-sm text-ink-muted">
            Preferences saved here are synced via{" "}
            <span className="font-mono text-xs">PATCH /api/profile</span> and enforced by
            the backend on every search and cart action.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => setLogoutModalOpen(true)}>
          Sign out
        </Button>
      </div>

      {unknownAllergens.length > 0 ? (
        <div className="rounded-xl border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning">
          <p className="font-medium">Blocking unknown allergens active</p>
          <p className="mt-1 text-xs">
            Saved custom entries ({unknownAllergens.join(", ")}) are preserved and treated
            as fail-closed blocking conditions by the commerce policy.
          </p>
        </div>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Dietary &amp; delivery settings</CardTitle>
          <CardDescription>
            {user?.email ? (
              <span>
                Account email: <span className="font-mono text-xs">{user.email}</span>
              </span>
            ) : (
              "Authenticated account preferences."
            )}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {saveSuccess ? (
            <div
              role="status"
              className="mb-4 rounded-lg border border-success-border bg-success-soft px-3 py-2.5 text-sm text-success"
            >
              Profile updated successfully.
            </div>
          ) : null}

          {saveError ? (
            <div
              role="alert"
              className="mb-4 rounded-lg border border-danger-border bg-danger-soft px-3 py-2.5 text-sm text-danger"
            >
              {saveError}
            </div>
          ) : null}

          <form onSubmit={handleSave} className="space-y-4" noValidate>
            <Input
              label="Full name"
              name="name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
            />

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="profile-diet" className="text-sm font-medium text-ink">
                  Diet
                </label>
                <select
                  id="profile-diet"
                  value={diet}
                  onChange={(e) => setDiet(e.target.value as DietValue)}
                  className="h-10 rounded-lg border border-border-strong bg-surface px-3 text-sm text-ink hover:border-stone-400 focus:border-accent"
                >
                  {DIET_VALUES.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor="profile-city" className="text-sm font-medium text-ink">
                  City
                </label>
                <select
                  id="profile-city"
                  value={city}
                  onChange={(e) => setCity(e.target.value as CityValue)}
                  className="h-10 rounded-lg border border-border-strong bg-surface px-3 text-sm text-ink hover:border-stone-400 focus:border-accent"
                >
                  {CITY_VALUES.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <fieldset className="space-y-2">
              <legend className="text-sm font-medium text-ink">
                Excluded allergens
              </legend>
              <div className="flex flex-wrap gap-2">
                {CANONICAL_ALLERGENS.map((item) => {
                  const selected = allergens.includes(item);
                  return (
                    <button
                      key={item}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => toggleAllergen(item)}
                      className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                        selected
                          ? "border-accent bg-accent-soft text-accent"
                          : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle"
                      }`}
                    >
                      {item.replace("_", " ")}
                    </button>
                  );
                })}
              </div>
              <Input
                label="Other allergens (comma-separated)"
                name="customAllergens"
                placeholder="e.g. sesame, fish"
                value={customAllergens}
                onChange={(e) => setCustomAllergens(e.target.value)}
              />
            </fieldset>

            <div className="grid gap-4 sm:grid-cols-2">
              <Input
                label="Default budget (₹)"
                type="number"
                name="budget"
                min={1}
                step={1}
                placeholder="No default budget"
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
              />
              <Input
                label="Delivery address"
                name="address"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                maxLength={300}
              />
            </div>

            <div className="flex items-center justify-between border-t border-border pt-4">
              {profile ? (
                <Badge tone="neutral" className="font-mono text-[11px]">
                  Updated {new Date(profile.updated_at).toLocaleDateString()}
                </Badge>
              ) : (
                <span />
              )}
              <Button type="submit" loading={saving}>
                Save changes
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Modal
        open={logoutModalOpen}
        onClose={() => setLogoutModalOpen(false)}
        title="Sign out?"
        description="Your current bearer token will be revoked and removed from this browser tab."
      >
        <div className="flex items-center justify-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setLogoutModalOpen(false)}
          >
            Cancel
          </Button>
          <Button
            variant="danger"
            size="sm"
            loading={loggingOut}
            onClick={handleConfirmLogout}
          >
            Sign out
          </Button>
        </div>
      </Modal>
    </div>
  );
}

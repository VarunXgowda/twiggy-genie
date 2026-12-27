"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { Button } from "@/components/ui/Button";
import { ColdStartNotice } from "@/components/ui/ColdStartNotice";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import { Input } from "@/components/ui/Input";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { ApiError } from "@/lib/api-client";
import {
  CANONICAL_ALLERGENS,
  CITY_VALUES,
  DIET_VALUES,
  type CityValue,
  type DietValue,
} from "@/lib/types";

export default function SignupPage() {
  const router = useRouter();
  const { status, signup } = useAuth();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [diet, setDiet] = useState<DietValue>("veg");
  const [city, setCity] = useState<CityValue>("Bengaluru");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [customAllergen, setCustomAllergen] = useState("");
  const [budget, setBudget] = useState("");
  const [address, setAddress] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (status === "authenticated") {
      router.replace("/discover");
    }
  }, [status, router]);

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item],
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (!email.trim()) {
      setError("Please enter a valid email address.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }

    const extraAllergens = customAllergen
      .split(",")
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    const mergedAllergens = Array.from(new Set([...allergens, ...extraAllergens]));

    let parsedBudget: number | null = null;
    if (budget.trim()) {
      const value = Number(budget.trim());
      if (!Number.isInteger(value) || value <= 0) {
        setError("Default budget must be a positive whole number.");
        return;
      }
      parsedBudget = value;
    }

    setSubmitting(true);
    try {
      await signup({
        email: email.trim(),
        password,
        name: name.trim(),
        diet,
        allergens: mergedAllergens,
        address: address.trim(),
        city,
        default_budget: parsedBudget,
      });
      router.replace("/login?registered=1");
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.isConflict) {
          setError("An account with that email already exists. Try signing in instead.");
        } else if (err.isValidationError && err.fieldErrors.length > 0) {
          setError(err.fieldErrors[0].msg);
        } else {
          setError(err.message);
        }
      } else {
        setError("Could not create your account right now. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Create your account</CardTitle>
        <CardDescription>
          Dietary preferences and allergens are enforced server-side on every order.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {error ? (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-danger-border bg-danger-soft px-3 py-2.5 text-sm text-danger"
          >
            {error}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-3.5" noValidate>
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Input
              label="Full name"
              name="name"
              autoComplete="name"
              placeholder="Optional"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
            />

            <Input
              label="Email"
              type="email"
              name="email"
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <PasswordInput
            label="Password"
            name="password"
            autoComplete="new-password"
            hint="At least 8 characters."
            placeholder="Create a strong password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={8}
            maxLength={128}
            required
          />

          <div className="grid gap-3.5 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="signup-diet" className="text-sm font-medium text-ink">
                Diet
              </label>
              <select
                id="signup-diet"
                value={diet}
                onChange={(e) => setDiet(e.target.value as DietValue)}
                className="h-11 rounded-[10px] border border-border-strong bg-surface px-3 text-sm text-ink hover:border-ink-subtle focus:border-accent sm:h-10"
              >
                {DIET_VALUES.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="signup-city" className="text-sm font-medium text-ink">
                City
              </label>
              <select
                id="signup-city"
                value={city}
                onChange={(e) => setCity(e.target.value as CityValue)}
                className="h-11 rounded-[10px] border border-border-strong bg-surface px-3 text-sm text-ink hover:border-ink-subtle focus:border-accent sm:h-10"
              >
                {CITY_VALUES.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <fieldset className="space-y-2 rounded-[12px] border border-border bg-paper/70 p-3">
            <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">
              Allergens to exclude
            </legend>
            <div className="flex flex-wrap gap-1.5">
              {CANONICAL_ALLERGENS.map((item) => {
                const selected = allergens.includes(item);
                return (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleAllergen(item)}
                    className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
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
              hint="Unknown allergens are saved and treated as blocking for safety."
              value={customAllergen}
              onChange={(e) => setCustomAllergen(e.target.value)}
            />
          </fieldset>

          <div className="grid gap-3.5 sm:grid-cols-2">
            <Input
              label="Default budget (₹)"
              type="number"
              name="budget"
              min={1}
              step={1}
              placeholder="Optional"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
            <Input
              label="Delivery address"
              name="address"
              placeholder="Optional"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              maxLength={300}
            />
          </div>

          <ColdStartNotice active={submitting} />

          <Button type="submit" size="lg" className="w-full" loading={submitting}>
            Create account
          </Button>
        </form>

        <p className="mt-5 text-center text-sm text-ink-muted">
          Already have an account?{" "}
          <Link href="/login" className="font-medium text-accent hover:underline">
            Sign in
          </Link>
        </p>
      </CardContent>
    </Card>
  );
}

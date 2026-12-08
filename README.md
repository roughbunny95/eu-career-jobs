# Career Site Jobs: Personio, Teamtailor, Greenhouse, Lever, Ashby, Workable, SmartRecruiters

Get every open job from company careers pages on **7 hiring platforms** in **one clean, identical schema**. Paste the careers page URLs, the Actor recognises the platform by itself and reads the official public job feed each platform publishes.

Built for people who track hiring at a list of companies: recruiters and agencies, sales teams using hiring as a buying signal, job boards, market researchers and AI agents.

## Why this Actor

- **One Actor, seven platforms.** Personio, Teamtailor, Greenhouse, Lever, Ashby, Workable and SmartRecruiters, mixed freely in one run. Strong on European companies (Personio and Teamtailor), complete for US tech (Greenhouse, Lever, Ashby).
- **Paste any URL.** Careers page, job link, Teamtailor custom domain (`jobs.company.com`) or `platform:company`. No need to know which platform a company uses.
- **New-jobs monitor.** Turn on *Only jobs not seen in earlier runs*, schedule the Actor daily, and pay only for jobs you have not received before.
- **Official public feeds only.** No browser, no login, no proxies: the same feeds the companies use to publish their jobs. Runs are fast and rarely break.
- **No personal data.** Recruiter names are never collected; e-mail addresses and phone numbers inside descriptions are removed.
- **Filters before you pay.** Title keywords, excluded words, location and remote-only filters are applied before results are saved.

## Input

| Field | What it does |
|---|---|
| `companies` | Careers page URLs or `platform:company`, one per line |
| `includeDescription` | Full description as plain text (default on) |
| `keywords` / `excludeKeywords` | Title must / must not contain |
| `locations` | Location or country must contain, e.g. `Italy`, `Berlin`, `Remote` |
| `remoteOnly` | Only remote jobs |
| `onlyNewJobs` + `monitorName` | Return only jobs not returned by earlier runs |
| `maxJobsPerCompany` | Cap per company (0 = no limit) |
| `personioLanguage` | Language of Personio feeds |

```json
{
  "companies": [
    "https://acme.jobs.personio.de",
    "https://jobs.lever.co/leverdemo",
    "https://apply.workable.com/hirefellows/",
    "greenhouse:gitlab"
  ],
  "locations": ["Italy", "Remote"],
  "onlyNewJobs": true
}
```

## Output

One row per job, the same fields for every platform. A field the platform does not publish is `null`.

```json
{
  "platform": "personio",
  "company": "teamative",
  "companyName": "teamative Germany GmbH",
  "jobId": "2898649",
  "title": "HR Specialist People & Culture",
  "department": "People & Culture",
  "location": "DE - Stuttgart",
  "locations": ["DE - Stuttgart"],
  "country": null,
  "remote": null,
  "workplaceType": null,
  "employmentType": "temporary / full-time",
  "seniority": "experienced",
  "salaryMin": 48000,
  "salaryMax": 58000,
  "salaryCurrency": "EUR",
  "salaryPeriod": "year",
  "postedAt": "2026-11-20T15:09:10Z",
  "url": "https://teamative.jobs.personio.de/job/2898649",
  "applyUrl": "https://teamative.jobs.personio.de/job/2898649",
  "descriptionText": "…",
  "scrapedAt": "2026-12-08T10:00:00Z",
  "isNew": true
}
```

The run's `OUTPUT` record lists every company with its status (`ok`, `failed`, `skipped`) and the number of jobs, so you can see at a glance which careers pages need a closer look.

## Pricing

You pay per job saved to the dataset. Companies that fail, filtered-out jobs and, in monitor mode, jobs you already received are never charged. The Actor stops at the spending limit you set for the run.

## Good to know

- There is no public directory of the companies on these platforms: you choose the companies to track.
- Salary appears only where the platform publishes it (Lever, Ashby, some Personio boards).
- Teamtailor feeds list the jobs on the careers site's main feed; very large Teamtailor sites may expose only the first page.
- SmartRecruiters descriptions need one extra request per job, so runs with descriptions on large SmartRecruiters boards take longer.

## Legal

The Actor reads only public, unauthenticated job feeds that the platforms provide for publishing job openings, and it does not collect personal data. It is not affiliated with any of the platforms named here.

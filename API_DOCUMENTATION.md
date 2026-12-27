# CampManager API

Request and answer fields for every route are at `/docs` on a running server (OpenAPI at `/openapi.json`). This page covers what that page cannot: how signing in works, who may call what, and the limits.

The rules behind all of this are in [docs/access-and-money-rules.md](docs/access-and-money-rules.md).

## Requests and answers

Bodies and answers are JSON inside `data`:

```json
{ "data": { "amount": 150 } }
```

`POST /camps/send-email` is the one exception: its body is not wrapped.

A refusal carries a code and a message that can be shown to the person:

```json
{ "data": { "code": "CONFLICT", "message": "The camp is full", "details": null } }
```

| Status | Meaning |
|---|---|
| 400, 422 | Something in the request is wrong. `details` names the field |
| 401 | Not signed in, or the sign-in ran out |
| 403 | Signed in, but not allowed |
| 404 | No such record |
| 409 | It clashes with what is already there, such as a full camp |
| 429 | Too many tries. Wait and try again |

## Signing in as staff

Send `Authorization: Bearer <access token>` on every staff route.

- **Password:** `POST /auth/login`
- **Code by text:** `POST /auth/code/request`, then `POST /auth/code/verify`. The answer to a request is the same whether or not the number belongs to anyone.
- **New access token:** `POST /auth/refresh` with the refresh token
- An access token lasts 24 hours in production and a refresh token 30 days.

`GET /auth/me` returns the person's organisations and camps, and the pages they can open in each.

**Creating accounts.** There is no staff sign-up. A manager adds each person with `POST /organisations/<organisation_id>/team`, then gives them a job in a camp with `PUT …/team/<user_id>/camps/<camp_id>`.

| Job | Pages |
|---|---|
| `gate` | `check_in` |
| `rooms` | `rooms`, `room_allocations` |
| `kitchen` | `food`, `food_allocations` |
| `finance` | `payments`, `financials`, `pledges` |
| `shop` | `inventory`, `purchases` |

A volunteer with no named job has their own list of pages. `registrations` is only ever given that way.

## Opening a camper's own record

1. `POST /register/otp/request` with the camper code. A one-time code goes to the phone and email on the registration.
2. `POST /register/otp/verify` with both codes. The answer holds a camper token.
3. Send that token as `Authorization: Bearer <camper token>` on that camper's routes below.

The one-time code lasts ten minutes, works once, and locks after five wrong tries. The camper token opens one record for two hours, and no staff route.

## Sign-up links

`<door_name>` in the routes below is either a camp ID, for the camp's own form, or the token of a registration link.

## Limits

Each address may call these a limited number of times. Other routes have no limit.

| Routes | Each minute |
|---|---|
| `/register/otp/…` | 10 |
| `/auth/login`, `/auth/code/…` | 20 |
| `POST /register/<door_name>` and its `/waitlist` | 60 |

## Who may call what

The source is `app/_shared/access.py`. A new route needs a rule there and a line here, and tests fail without them. Names in code style, such as `payments`, are page permissions: any one of those listed is enough. Managers can use every route in their own organisation.

### Accounts and signing in

| Route | Who |
|---|---|
| `POST /auth/code/request` | Anyone |
| `POST /auth/code/verify` | Anyone |
| `POST /auth/login` | Anyone |
| `POST /auth/logout` | Anyone signed in |
| `GET /auth/me` | Anyone signed in |
| `PUT /auth/me` | Anyone signed in |
| `PUT /auth/me/password` | Anyone signed in |
| `POST /auth/refresh` | Anyone |

### Organisation, team and churches

| Route | Who |
|---|---|
| `GET /organisations/<organisation_id>` | Members of the organisation |
| `PUT /organisations/<organisation_id>` | Managers |
| `GET /organisations/<organisation_id>/churches` | Managers |
| `POST /organisations/<organisation_id>/churches` | Managers |
| `PUT /organisations/<organisation_id>/churches/<church_id>` | Managers |
| `DELETE /organisations/<organisation_id>/churches/<church_id>` | Managers |
| `POST /organisations/<organisation_id>/churches/import` | Managers |
| `GET /organisations/<organisation_id>/history` | Managers |
| `GET /organisations/<organisation_id>/logo` | Anyone |
| `PUT /organisations/<organisation_id>/logo` | Managers |
| `DELETE /organisations/<organisation_id>/logo` | Managers |
| `GET /organisations/<organisation_id>/team` | Managers |
| `POST /organisations/<organisation_id>/team` | Managers |
| `PATCH /organisations/<organisation_id>/team/<user_id>` | Managers |
| `DELETE /organisations/<organisation_id>/team/<user_id>` | Managers |
| `PUT /organisations/<organisation_id>/team/<user_id>/camps/<camp_id>` | Managers |
| `DELETE /organisations/<organisation_id>/team/<user_id>/camps/<camp_id>` | Managers |
| `POST /organisations/<organisation_id>/team/<user_id>/reset-sign-in` | Managers |

### Public sign-up

| Route | Who |
|---|---|
| `GET /register/<door_name>` | Anyone |
| `POST /register/<door_name>` | Anyone |
| `GET /register/<door_name>/program` | Anyone |
| `POST /register/<door_name>/waitlist` | Anyone |

### A camper's own record

| Route | Who |
|---|---|
| `POST /register/otp/request` | Anyone |
| `POST /register/otp/verify` | Anyone |
| `GET /register/registration/<registration_id>` | The camper, for this record |
| `PUT /register/registration/<registration_id>` | The camper, for this record |
| `GET /register/registration/<registration_id>/form` | The camper, for this record |
| `GET /register/registration/<registration_id>/qr-code` | The camper, for this record |

### Campers, the desk, groups and the waitlist

| Route | Who |
|---|---|
| `GET /camps/<camp_id>/churches/progress` | `registrations` or `check_in` |
| `GET /camps/<camp_id>/desk` | `registrations` or `check_in` or `payments` or `pledges` or `purchases` or `room_allocations` or `food_allocations` |
| `GET /camps/<camp_id>/groups` | `registrations` or `payments` |
| `GET /camps/<camp_id>/registrations` | `registrations` or `check_in` or `payments` or `pledges` or `purchases` or `room_allocations` or `food_allocations` |
| `POST /camps/<camp_id>/registrations` | `registrations` |
| `POST /camps/<camp_id>/registrations/check-in` | `registrations` or `check_in` |
| `GET /camps/<camp_id>/waitlist` | `registrations` |
| `DELETE /camps/<camp_id>/waitlist/<entry_id>` | `registrations` |
| `POST /camps/<camp_id>/waitlist/<entry_id>/offer` | `registrations` |
| `GET /camps/registrations/<registration_id>` | `registrations` or `check_in` or `payments` or `pledges` or `purchases` or `room_allocations` or `food_allocations` |
| `PUT /camps/registrations/<registration_id>` | `registrations` |
| `POST /camps/registrations/<registration_id>/approve` | `registrations` |
| `POST /camps/registrations/<registration_id>/cancel` | `registrations` |
| `PATCH /camps/registrations/<registration_id>/checkin` | `registrations` or `check_in` |
| `POST /camps/registrations/<registration_id>/restore` | `registrations` |

### Payments and the ledger

| Route | Who |
|---|---|
| `GET /camps/<camp_id>/financials` | `financials` |
| `POST /camps/<camp_id>/financials` | `financials` |
| `GET /camps/<camp_id>/financials/counted-twice` | `financials` |
| `GET /camps/<camp_id>/history` | Managers |
| `GET /camps/<camp_id>/payments` | `payments` |
| `POST /camps/<camp_id>/payments` | `payments` |
| `GET /camps/financials/<financial_id>` | `financials` |
| `PUT /camps/financials/<financial_id>` | `financials` |
| `DELETE /camps/financials/<financial_id>` | `financials` |
| `POST /camps/financials/<financial_id>/restore` | `financials` |
| `POST /camps/payments/<payment_id>/void` | `payments` |

### Overview, meals, rooms in bulk and the program

| Route | Who |
|---|---|
| `GET /camps/<camp_id>/meals` | `food` or `food_allocations` |
| `GET /camps/<camp_id>/meals/<food_id>/served` | `food` or `food_allocations` |
| `POST /camps/<camp_id>/meals/serve` | `food_allocations` |
| `GET /camps/<camp_id>/overview` | Members of the camp |
| `GET /camps/<camp_id>/program` | Members of the camp |
| `POST /camps/<camp_id>/program` | Managers |
| `PUT /camps/<camp_id>/program/<session_id>` | Managers |
| `DELETE /camps/<camp_id>/program/<session_id>` | Managers |
| `POST /camps/<camp_id>/room-allocations/batch` | `room_allocations` |
| `POST /camps/<camp_id>/room-allocations/suggest` | `room_allocations` |
| `POST /camps/<camp_id>/rooms/batch` | `rooms` |

### Camps, set-up, shop, pledges and rooms

| Route | Who |
|---|---|
| `GET /camps` | Anyone signed in |
| `POST /camps` | A manager of any organisation |
| `GET /camps/<camp_id>` | Members of the camp |
| `PUT /camps/<camp_id>` | Managers |
| `DELETE /camps/<camp_id>` | Managers |
| `GET /camps/<camp_id>/categories` | Members of the camp |
| `POST /camps/<camp_id>/categories` | Managers |
| `GET /camps/<camp_id>/churches` | Members of the camp |
| `POST /camps/<camp_id>/custom-fields` | Managers |
| `GET /camps/<camp_id>/custom-fields` | Members of the camp |
| `GET /camps/<camp_id>/foods` | `food` or `food_allocations` |
| `POST /camps/<camp_id>/foods` | `food` |
| `GET /camps/<camp_id>/inventory` | `inventory` or `purchases` |
| `POST /camps/<camp_id>/inventory` | `inventory` |
| `GET /camps/<camp_id>/pledges` | `pledges` |
| `POST /camps/<camp_id>/pledges` | `pledges` |
| `GET /camps/<camp_id>/pledges/stats` | `pledges` |
| `GET /camps/<camp_id>/purchases` | `purchases` |
| `POST /camps/<camp_id>/purchases` | `purchases` |
| `GET /camps/<camp_id>/registration-links` | `registrations` |
| `POST /camps/<camp_id>/registration-links` | Managers |
| `GET /camps/<camp_id>/room-allocations` | `rooms` or `room_allocations` |
| `POST /camps/<camp_id>/room-allocations` | `room_allocations` |
| `GET /camps/<camp_id>/rooms` | `rooms` or `room_allocations` |
| `POST /camps/<camp_id>/rooms` | `rooms` |
| `PUT /camps/categories/<category_id>` | Managers |
| `DELETE /camps/categories/<category_id>` | Managers |
| `PUT /camps/custom-fields/<field_id>` | Managers |
| `DELETE /camps/custom-fields/<field_id>` | Managers |
| `DELETE /camps/food-allocations/<allocation_id>` | `food_allocations` |
| `GET /camps/foods/<food_id>` | `food` or `food_allocations` |
| `PUT /camps/foods/<food_id>` | `food` |
| `DELETE /camps/foods/<food_id>` | `food` |
| `GET /camps/inventory/<inventory_id>` | `inventory` or `purchases` |
| `PUT /camps/inventory/<inventory_id>` | `inventory` |
| `DELETE /camps/inventory/<inventory_id>` | `inventory` |
| `DELETE /camps/pledge-fulfillments/<fulfillment_id>` | `pledges` |
| `GET /camps/pledges/<pledge_id>` | `pledges` |
| `PUT /camps/pledges/<pledge_id>` | `pledges` |
| `DELETE /camps/pledges/<pledge_id>` | `pledges` |
| `POST /camps/pledges/<pledge_id>/fulfillments` | `pledges` |
| `GET /camps/pledges/<pledge_id>/fulfillments` | `pledges` |
| `PATCH /camps/pledges/<pledge_id>/status` | `pledges` |
| `GET /camps/purchases/<purchase_id>` | `purchases` |
| `PUT /camps/purchases/<purchase_id>` | `purchases` |
| `DELETE /camps/purchases/<purchase_id>` | `purchases` |
| `GET /camps/registration-links/<link_id>` | `registrations` |
| `PUT /camps/registration-links/<link_id>` | Managers |
| `DELETE /camps/registration-links/<link_id>` | Managers |
| `PATCH /camps/registration-links/<link_id>/toggle` | Managers |
| `GET /camps/registrations/<registration_id>/pledges` | `pledges` |
| `GET /camps/room-allocations/<allocation_id>` | `rooms` or `room_allocations` |
| `PUT /camps/room-allocations/<allocation_id>` | `room_allocations` |
| `DELETE /camps/room-allocations/<allocation_id>` | `room_allocations` |
| `GET /camps/rooms/<room_id>` | `rooms` or `room_allocations` |
| `PUT /camps/rooms/<room_id>` | `rooms` |
| `DELETE /camps/rooms/<room_id>` | `rooms` |
| `POST /camps/send-email` | Anyone signed in |

### Report

| Route | Who |
|---|---|
| `GET /camps/<camp_id>/report` | `financials` |

### Server

| Route | Who |
|---|---|
| `GET /` | Anyone |
| `GET /health` | Anyone |

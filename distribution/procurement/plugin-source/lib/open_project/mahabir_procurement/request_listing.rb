# frozen_string_literal: true

require "open_project/mahabir_procurement/internal_client"

module OpenProject
  module MahabirProcurement
    module RequestListing
      private

      # Apply the same member visibility rule as the existing request timeline.
      def visible_people(rows)
        rows.group_by { |_, wp| wp.project_id }.transform_values do |entries|
          project = entries.first.last.project
          names = { current_user.id => current_user.name }
          if current_user.allowed_in_project?(:view_members, project)
            ids = entries.flat_map { |row, _| [row["requester_user_id"], *row["pending_ids"]] }.compact.uniq
            project.users.active.where(id: ids).each { |user| names[user.id] = user.name }
          end
          names
        end
      end

      def listing_row(candidate, work_package, people)
        path = project_work_package_path(work_package.project, work_package)
        members = people.fetch(work_package.project_id, {})
        requester = candidate["requester_user_id"]
        pending = Array(candidate["pending_ids"]).map { |id| members[id] || "User ##{id}" }
        waiting = case candidate["status"]
                  when "draft", "changes_requested" then members[requester]
                  when "approved" then "Procurement handoff"
                  else pending.join(", ").presence
                  end
        candidate.slice("id", "project_id", "work_package_id", "title", "status", "relation", "bucket", "action")
          .merge("project_name" => work_package.project.name,
                 "requester" => members[requester] || "User ##{requester}",
                 "waiting_on" => waiting,
                 "estimated_total" => candidate["estimated_total"],
                 "item_count" => candidate["item_count"],
                 "updated_at" => candidate["updated_at"],
                 "revision" => candidate["revision"],
                 "description" => candidate["description"].presence || candidate["title"].presence || work_package.subject,
                 "work_package_subject" => work_package.subject,
                 "work_package_url" => "#{path}/procurement?procurement_request_id=#{candidate.fetch('id')}")
      end
    end
  end
end
